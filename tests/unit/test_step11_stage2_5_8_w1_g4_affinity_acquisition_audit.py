#!/usr/bin/env python3
"""Unit tests for the Stage 2.5.8 W1 G4 public affinity acquisition probe."""

from __future__ import annotations

import ast
import csv
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "benchmarks/docking_search_v2/step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py"
EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_8/w1"
JSON_PATH = EVIDENCE_DIR / "step11_stage2_5_8_w1_g4_affinity_acquisition_probe.json"
MD_PATH = EVIDENCE_DIR / "step11_stage2_5_8_w1_g4_affinity_acquisition_probe.md"
CSV_NAMES = (
    "step11_stage2_5_8_w1_source_version_cutoff_comparison.csv",
    "step11_stage2_5_8_w1_live_source_check_log.csv",
    "step11_stage2_5_8_w1_candidate_verification_table.csv",
    "step11_stage2_5_8_w1_acquisition_route_decision_table.csv",
    "step11_stage2_5_8_w1_stage_denominator_ledger.csv",
)
FORBIDDEN_IMPORT_ROOTS = frozenset(
    {"torch", "requests", "urllib", "urllib3", "http", "socket", "httpx", "aiohttp"}
)
SUBPROCESS_IMPORT_PROBE = r"""
import json
import runpy
import sys

mode = sys.argv[1]
script_path = sys.argv[2]
forbidden = set(json.loads(sys.argv[3]))
if mode == "blocked":
    sys.modules["torch"] = None
torch_state_before = (
    "ABSENT"
    if "torch" not in sys.modules
    else ("NONE" if sys.modules["torch"] is None else "PRESENT")
)
attempted = []


def audit_hook(event, args):
    if event == "import" and args:
        module_name = args[0]
        if isinstance(module_name, str) and module_name.split(".")[0] in forbidden:
            attempted.append(module_name)


sys.addaudithook(audit_hook)
status = "IMPORT_OK"
error = ""
try:
    runpy.run_path(script_path, run_name="stage2_5_8_import_probe")
except BaseException as exc:
    status = "IMPORT_FAILED"
    error = f"{type(exc).__name__}: {exc}"
torch_state_after = (
    "ABSENT"
    if "torch" not in sys.modules
    else ("NONE" if sys.modules["torch"] is None else "PRESENT")
)
print(
    json.dumps(
        {
            "status": status,
            "error": error,
            "attempted_forbidden_imports": attempted,
            "torch_state_before": torch_state_before,
            "torch_state_after": torch_state_after,
        }
    )
)
"""


def load_audit_module() -> Any:
    spec = importlib.util.spec_from_file_location("stage2_5_8_audit_under_test", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_evidence() -> dict[str, Any]:
    assert JSON_PATH.is_file()
    return json.loads(JSON_PATH.read_text(encoding="utf-8"))


def _read_csv(name: str) -> tuple[list[str], list[dict[str, str]]]:
    with (EVIDENCE_DIR / name).open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def _forbidden_import_roots(source: str) -> set[str]:
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    return imported & set(FORBIDDEN_IMPORT_ROOTS)


def _run_import_probe(mode: str, script_path: Path) -> dict[str, Any]:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            SUBPROCESS_IMPORT_PROBE,
            mode,
            str(script_path),
            json.dumps(sorted(FORBIDDEN_IMPORT_ROOTS)),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines, result.stderr
    return json.loads(lines[-1])


def test_script_imports_without_torch_or_network_modules() -> None:
    source = SCRIPT_PATH.read_text(encoding="utf-8")
    assert _forbidden_import_roots(source) == set()


def test_script_imports_cleanly_in_normal_subprocess_state() -> None:
    result = _run_import_probe("normal", SCRIPT_PATH)
    assert result["status"] == "IMPORT_OK", result
    assert result["attempted_forbidden_imports"] == []
    assert result["torch_state_before"] in {"ABSENT", "PRESENT"}
    assert result["torch_state_after"] == result["torch_state_before"]


def test_script_imports_cleanly_when_torch_is_blocked() -> None:
    result = _run_import_probe("blocked", SCRIPT_PATH)
    assert result["status"] == "IMPORT_OK", result
    assert result["attempted_forbidden_imports"] == []
    assert result["torch_state_before"] == "NONE"
    assert result["torch_state_after"] == "NONE"


def test_import_checks_are_order_independent_under_preblocked_torch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "torch", None)
    assert "torch" in sys.modules and sys.modules["torch"] is None
    test_script_imports_without_torch_or_network_modules()
    test_script_imports_cleanly_in_normal_subprocess_state()
    test_script_imports_cleanly_when_torch_is_blocked()
    assert "torch" in sys.modules and sys.modules["torch"] is None


def test_ast_forbidden_import_check_detects_counterexamples() -> None:
    for source, expected in (
        ("import torch\n", {"torch"}),
        ("from socket import socket\n", {"socket"}),
        ("import urllib.request\n", {"urllib"}),
        ("import requests, httpx\n", {"requests", "httpx"}),
        ("import json, pathlib\n", set()),
    ):
        assert _forbidden_import_roots(source) == expected
    source = SCRIPT_PATH.read_text(encoding="utf-8")
    assert _forbidden_import_roots(source) == set()
    assert _forbidden_import_roots(source + "\nimport socket\n") == {"socket"}


def test_subprocess_import_probe_detects_actual_forbidden_import_attempts(tmp_path: Path) -> None:
    network_script = tmp_path / "network_import_counterexample.py"
    network_script.write_text("import socket\nfrom urllib import request\n", encoding="utf-8")
    network_probe = _run_import_probe("normal", network_script)
    assert network_probe["status"] == "IMPORT_OK", network_probe
    attempted_roots = {
        name.split(".")[0] for name in network_probe["attempted_forbidden_imports"]
    }
    assert {"socket", "urllib"} <= attempted_roots

    torch_script = tmp_path / "torch_import_counterexample.py"
    torch_script.write_text("import torch\n", encoding="utf-8")
    torch_probe = _run_import_probe("blocked", torch_script)
    assert torch_probe["status"] == "IMPORT_FAILED", torch_probe
    assert torch_probe["torch_state_before"] == "NONE"
    assert torch_probe["torch_state_after"] == "NONE"
    assert "torch" in torch_probe["attempted_forbidden_imports"]


def test_verify_pinned_file_fails_closed_on_changed_or_missing_content(tmp_path: Path) -> None:
    module = load_audit_module()
    payload = b'{"status": "frozen"}\n'
    path = tmp_path / "frozen.json"
    path.write_bytes(payload)
    good_sha = hashlib.sha256(payload).hexdigest()
    record = module.verify_pinned_file(path, len(payload), good_sha)
    assert record["sha256"] == good_sha
    assert record["bytes"] == len(payload)

    # Same-length tamper must still fail the digest check.
    tampered = b'{"status": "tamper"}\n'
    assert len(tampered) == len(payload)
    path.write_bytes(tampered)
    with pytest.raises(ValueError, match="Pinned artifact changed"):
        module.verify_pinned_file(path, len(payload), good_sha)

    path.unlink()
    with pytest.raises(FileNotFoundError, match="Required pinned local artifact missing"):
        module.verify_pinned_file(path, len(payload), good_sha)


def test_verify_input_evidence_fails_closed_on_tampered_digest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = load_audit_module()
    relative = "benchmarks/docking_search_v2/evidence/synthetic.json"
    target = tmp_path / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = b'{"synthetic": true}\n'
    target.write_bytes(payload)
    expected_sha = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(
        module,
        "INPUT_EVIDENCE",
        ((relative, len(payload), expected_sha, "test", "synthetic test input"),),
    )
    records = module.verify_input_evidence()
    assert records[0]["sha256"] == expected_sha
    target.write_bytes(b'{"synthetic": false}\n')
    with pytest.raises(ValueError, match="Pinned artifact changed"):
        module.verify_input_evidence()


def test_archive_metadata_comparison_fail_closed_behaviour() -> None:
    module = load_audit_module()
    frozen = {
        "status": 200,
        "url": "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.zip",
        "headers": {
            "etag": 'W/"594896669-1796923156921"',
            "last-modified": "Thu, 10 Dec 2026 17:19:16 GMT",
            "content-length": "594896669",
        },
    }
    live_unchanged = {
        "http_status": "HTTP/2 200",
        "etag": 'W/"594896669-1796923156921"',
        "last-modified": "Thu, 10 Dec 2026 17:19:16 GMT",
        "content-length": "594896669",
    }
    unchanged = module.classify_archive_metadata(frozen, live_unchanged)
    assert unchanged["metadata_identical"] is True
    assert unchanged["classification"] == "UNCHANGED_SINCE_FROZEN_CUTOFF"
    assert unchanged["admissible_new_direct_affinity_rows_counted"] == 0
    assert unchanged["new_archive_bytes_verified_in_this_audit"] is False

    live_changed = dict(live_unchanged, etag='W/"new-etag"', **{"content-length": "600000000"})
    changed = module.classify_archive_metadata(frozen, live_changed)
    assert changed["metadata_identical"] is False
    assert changed["changed_fields"].keys() == {"etag", "content_length"}
    assert changed["classification"] == "ARCHIVE_METADATA_CHANGED_PENDING_FULL_HASH_AND_SCHEMA_VERIFICATION"
    assert changed["admissible_new_direct_affinity_rows_counted"] == 0
    assert changed["new_archive_bytes_verified_in_this_audit"] is None
    assert "No new rows admitted" in changed["fail_closed_behaviour"]


def test_catalog_change_classification_and_unreviewed_change_fails_closed() -> None:
    module = load_audit_module()
    known_changes = [
        {
            "frozen_line": "( 248.74 MB, updated 2026-10-31)",
            "live_line": "( 0 Bytes, updated 1969-12-31)",
        },
        {
            "frozen_line": "IDs in BindingDB. 396.56 KB, updated 2026-12-26)",
            "live_line": "IDs in BindingDB. 396.56 KB, updated 2026-12-27)",
        },
    ]
    known = module.classify_catalog_changes(known_changes)
    assert known["classification"] == "KNOWN_NON_AFFINITY_METADATA_CHANGES_ONLY"
    assert known["change_count"] == 2
    assert known["unknown_changes"] == []
    assert known["requires_owner_review"] is False
    assert known["admissible_new_direct_affinity_rows_counted"] == 0

    unreviewed = module.classify_catalog_changes(
        [{"frozen_line": "BindingDB_All_202612_tsv.zip (567 MB)", "live_line": "BindingDB_All_202701_tsv.zip (600 MB)"}]
    )
    assert unreviewed["classification"] == "CONTAINS_UNREVIEWED_OR_AFFINITY_RELEVANT_CHANGE_FAIL_CLOSED"
    assert len(unreviewed["unknown_changes"]) == 1
    assert unreviewed["requires_owner_review"] is True
    assert unreviewed["admissible_new_direct_affinity_rows_counted"] == 0

    no_changes = module.classify_catalog_changes([])
    assert no_changes["classification"] == "NO_CATALOG_CHANGES"
    assert no_changes["requires_owner_review"] is False


def test_diff_catalog_lines_ignores_script_markup_and_detects_change() -> None:
    module = load_audit_module()
    frozen = "<html><script>var x=1;</script><p>Release A 2026-12-26</p><p>Same</p></html>"
    live = "<html><script>var y=2;</script><p>Release B 2026-12-27</p><p>Same</p></html>"
    frozen_lines = module.catalog_visible_lines(frozen)
    live_lines = module.catalog_visible_lines(live)
    assert frozen_lines == ["Release A 2026-12-26", "Same"]
    assert live_lines == ["Release B 2026-12-27", "Same"]
    changes = module.diff_catalog_lines(frozen_lines, live_lines)
    assert len(changes) == 1
    assert changes[0]["frozen_line"] == "Release A 2026-12-26"
    assert changes[0]["live_line"] == "Release B 2026-12-27"


def test_stereo_recheck_keeps_conflict_unresolved_and_never_promotes() -> None:
    module = load_audit_module()
    provided = "ZYIBCZWVLDODOL-UHFFFAOYSA-N"
    resolved_s = "ZYIBCZWVLDODOL-LURJTMIESA-N"
    row = module.classify_stereo_recheck(
        row_number="410527",
        provided_inchikey=provided,
        prior_resolved_inchikey=resolved_s,
        live_ccd_inchikey=resolved_s,
        live_pubchem_inchikey=resolved_s,
        coordinate_cif_matches_frozen=True,
        primary_article_fulltext_available=False,
        compound_label_status="UNKNOWN",
    )
    assert row["provided_stereo_status"] == "UNSPECIFIED"
    assert row["provided_vs_structure_key_mismatch"] == "CONFLICT_UNSPECIFIED_VS_STRUCTURE_STEREO"
    assert row["live_public_structure_stereo_verdict"] == (
        "S_STRUCTURE_CORROBORATED_BY_LIVE_RCSB_CCD_3D_AND_PUBCHEM"
    )
    assert row["primary_2012_article_experimental_stereo_statement"] == "UNCONFIRMED"
    assert row["compound_label_status"] == "UNKNOWN"
    assert row["opposite_enantiomer_experimentally_proven"] is False
    assert row["promotion_allowed"] is False
    assert row["disposition"] == "DEV_ONLY_NOT_PROMOTED"
    assert row["formal_increment_ki"] == 0
    assert row["formal_increment_kd"] == 0

    confirmed_primary = module.classify_stereo_recheck(
        row_number="410529",
        provided_inchikey="XMBSMMCPKFDGEO-UHFFFAOYSA-N",
        prior_resolved_inchikey="XMBSMMCPKFDGEO-ZETCQYMHSA-N",
        live_ccd_inchikey="XMBSMMCPKFDGEO-ZETCQYMHSA-N",
        live_pubchem_inchikey="XMBSMMCPKFDGEO-ZETCQYMHSA-N",
        coordinate_cif_matches_frozen=True,
        primary_article_fulltext_available=True,
        compound_label_status="MATCH",
    )
    assert confirmed_primary["primary_2012_article_experimental_stereo_statement"] == "CONFIRMED"
    assert confirmed_primary["promotion_allowed"] is False
    assert confirmed_primary["opposite_enantiomer_experimentally_proven"] is False

    inconsistent_live = module.classify_stereo_recheck(
        row_number="410529",
        provided_inchikey="XMBSMMCPKFDGEO-UHFFFAOYSA-N",
        prior_resolved_inchikey="XMBSMMCPKFDGEO-ZETCQYMHSA-N",
        live_ccd_inchikey="XMBSMMCPKFDGEO-ZETCQYMHSA-N",
        live_pubchem_inchikey="XMBSMMCPKFDGEO-ZETCQYMHSA-N",
        coordinate_cif_matches_frozen=False,
        primary_article_fulltext_available=False,
        compound_label_status="MATCH",
    )
    assert inconsistent_live["live_structure_stereo_consistent"] is False
    assert inconsistent_live["live_public_structure_stereo_verdict"] == "LIVE_SOURCE_STEREO_INCONSISTENT_FAIL_CLOSED"


def test_release_note_parser_ignores_aggregate_affinity_count_as_samples_and_detects_targets() -> None:
    module = load_audit_module()
    text = """Release notes 2026-12-23
Number of new affinity data: 11,057
Number of compounds (ligands) new to BindingDB: 7,050
Number of Targets new to BindingDB: 2
New Targets:
Target one (P12345): 4 inhibitors
Target two (Q99999): 6 inhibitors
Number of new Entries: 52
"""
    parsed = module.parse_release_note(text)
    assert parsed["number_of_new_affinity_data"] == 11057
    assert parsed["number_of_new_compounds"] == 7050
    assert parsed["number_of_new_targets"] == 2
    assert parsed["new_entries_chembl_release"] == 52
    assert parsed["target_count_mentions"] == 2
    assert parsed["contains_ddah1_or_o94760_target"] is False

    ddah1_text = text.replace("Target two (Q99999): 6 inhibitors", "DDAH1 (O94760): 1 inhibitor")
    assert module.parse_release_note(ddah1_text)["contains_ddah1_or_o94760_target"] is True


def test_committed_evidence_matches_script_and_frozen_invariants() -> None:
    assert JSON_PATH.is_file(), "Run the audit script before running evidence tests"
    assert MD_PATH.is_file()
    for name in CSV_NAMES:
        assert (EVIDENCE_DIR / name).is_file(), f"Missing evidence CSV: {name}"
    bundle_bytes = sum(path.stat().st_size for path in [JSON_PATH, MD_PATH, *(EVIDENCE_DIR / name for name in CSV_NAMES)])
    assert bundle_bytes < 2 * 1024 * 1024
    evidence = _read_evidence()
    assert evidence["schema_id"] == "betelgeuze.stage11_stage2_5_8_w1_g4_affinity_acquisition_probe/1.0.0"
    assert evidence["stage"] == "2.5.8"
    assert evidence["script_path"] == "benchmarks/docking_search_v2/step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py"
    assert evidence["script_sha256"] == _sha256(SCRIPT_PATH)
    assert evidence["branch"] == "codex/step11-s25-w1-g4"
    assert evidence["base_commit"] == "c6f1dc5ea5e544dbab27d136d5ab662b18272b83"

    invariants = evidence["frozen_invariants"]
    assert invariants["official_Ki_count"] == 2
    assert invariants["official_Ki_floor"] == 200
    assert invariants["official_Ki_shortfall"] == 198
    assert invariants["official_Kd_count"] == 0
    assert invariants["official_Kd_floor"] == 200
    assert invariants["official_Kd_shortfall"] == 200
    assert invariants["official_strict_verbatim_K"] == 101
    assert invariants["G4_STATUS"] == "BLOCKED"
    assert invariants["G6_STATUS"] == "BLOCKED"
    assert invariants["claim_flags"] == {
        "calibrated": False,
        "claim_safe": False,
        "product_qualified": False,
        "scientific_validity_green": False,
        "scientifically_validated": False,
    }
    assert invariants["locked_v1_absent"] is True
    assert invariants["frozen_policy_unchanged"] is True
    assert invariants["no_dev_promotion"] is True
    assert invariants["no_ic50_or_endpoint_substitution"] is True
    assert all(evidence["invariant_checks"].values())
    assert all(value is True for value in evidence["non_sealing_zero_torch_zero_network"].values())

    input_files = evidence["input_evidence_verification"]["files"]
    assert len(input_files) == 12
    assert evidence["input_evidence_verification"]["all_verified"] is True
    for record in input_files:
        path = REPO_ROOT / record["path"]
        assert path.is_file(), record["path"]
        assert path.stat().st_size == record["bytes"], record["path"]
        assert _sha256(path) == record["sha256"], record["path"]


def test_prior_frozen_audit_timeline_is_sorted_and_pinned() -> None:
    evidence = _read_evidence()
    timeline = evidence["prior_frozen_audit_timeline"]
    assert [item["stage"] for item in timeline] == ["2.5", "2.5.1", "2.5.2", "2.5.4", "2.5.5", "2.5.6", "2.5.7"]
    timestamps = [item["generated_at_utc"] for item in timeline]
    assert all(isinstance(value, str) and value for value in timestamps)
    assert timestamps == sorted(timestamps)
    assert evidence["latest_prior_frozen_audit"]["stage"] == "2.5.7"
    assert evidence["latest_prior_frozen_audit"]["generated_at_utc"] == "2026-12-28T04:50:47Z"
    assert evidence["latest_prior_frozen_audit"]["evidence_sha256"] == (
        "f87d9099587d98c18837add149118854b5090bad264c7a4b17a0ee2be1f325c5"
    )
    for item in timeline:
        assert item["evidence_path"].startswith("benchmarks/docking_search_v2/evidence/")
        assert (REPO_ROOT / item["evidence_path"]).is_file()
        assert len(item["evidence_sha256"]) == 64


def test_source_version_cutoff_comparison_content_and_fail_closed() -> None:
    evidence = _read_evidence()
    rows = evidence["source_version_cutoff_comparison"]
    assert [row["comparison_id"] for row in rows] == [f"C{i:02d}" for i in range(1, 21)]
    assert len(rows) == 20
    assert all(row["admissible_new_samples"] == 0 for row in rows)
    assert all(row["actual_verified_new_formal_Ki"] == 0 for row in rows)
    assert all(row["actual_verified_new_formal_Kd"] == 0 for row in rows)
    by_id = {row["comparison_id"]: row for row in rows}
    assert by_id["C01"]["interpretation"] == "UNCHANGED_SINCE_FROZEN_CUTOFF"
    assert by_id["C01"]["exact_change_summary"] == "none; ETag/Last-Modified/Content-Length identical"
    assert by_id["C02"]["interpretation"] == "UNCHANGED_MD5_SIDECAR"
    assert by_id["C03"]["interpretation"] == "KNOWN_NON_AFFINITY_METADATA_CHANGES_ONLY"
    assert by_id["C04"]["interpretation"] == "PRE_CUTOFF_WEBSITE_RELEASE_NOTE_NOT_A_NEW_DOWNLOADABLE_ARCHIVE_RELEASE"
    assert by_id["C05"]["live_sha256"]
    assert by_id["C06"]["live_sha256"]
    assert by_id["C07"]["live_sha256"] == by_id["C07"]["frozen_sha256"]
    assert by_id["C08"]["live_sha256"] == by_id["C08"]["frozen_sha256"]
    assert by_id["C14"]["live_sha256"] == by_id["C14"]["frozen_sha256"]
    assert by_id["C15"]["live_sha256"] == by_id["C15"]["frozen_sha256"]
    assert by_id["C16"]["live_sha256"] == by_id["C16"]["frozen_sha256"]
    assert "STILL_UNAVAILABLE" in by_id["C17"]["interpretation"]
    assert by_id["C18"]["interpretation"] == "BLOCKED_PRIOR_403_NOT_RETRIED; UNKNOWN_PRESERVED"
    assert by_id["C19"]["interpretation"] == "FROZEN_REJECTED_SOURCE_REFERENCE_ONLY_NOT_REAGGREGATED"
    assert by_id["C20"]["interpretation"] == "OUTSIDE_CURRENT_WHITELIST_OR_ACCESS_GATED; CANDIDATE ONLY_UNQUANTIFIED"

    binding = evidence["bindingdb_live_check"]
    comparison = binding["archive_metadata_comparison"]
    assert comparison["metadata_identical"] is True
    assert comparison["classification"] == "UNCHANGED_SINCE_FROZEN_CUTOFF"
    assert comparison["admissible_new_direct_affinity_rows_counted"] == 0
    catalog = binding["catalog_diff"]
    assert catalog["change_count"] == 2
    assert catalog["classification_result"]["classification"] == "KNOWN_NON_AFFINITY_METADATA_CHANGES_ONLY"
    assert catalog["classification_result"]["requires_owner_review"] is False
    note = binding["release_note_2026_12_23"]
    assert note["number_of_new_affinity_data"] == 11057
    assert note["number_of_new_compounds"] == 7050
    assert note["number_of_new_targets"] == 9
    assert note["new_entries_chembl_release"] == 52
    assert note["target_count_mentions"] == 9
    assert note["contains_ddah1_or_o94760_target"] is False
    rest = binding["rest_targeted_probe"]
    assert rest["http_status"] == 200
    assert rest["affinity_item_count"] == 129
    assert rest["pmid_21740101_row_count"] == 13
    assert rest["requested_dev_monomers_present"] == ["141899", "152699"]
    assert rest["raw_smiles_with_relative_stereo_flag__r___count"] == 16
    assert rest["duplicate_pmid_21740101_monomer_141899_extra_doi_row_present"] is True
    assert rest["admissible_new_formal_ki"] == 0
    assert rest["admissible_new_formal_kd"] == 0


def test_candidate_rows_preserve_dev_only_and_stereo_conflict() -> None:
    evidence = _read_evidence()
    rows = evidence["candidate_verification_rows"]
    assert [row["row_number"] for row in rows] == ["410527", "410529"]
    expected = {
        "410527": {
            "pdb_id": "3I4A",
            "comp": "LN5",
            "value_nM": 145000.0,
            "value_uM": 145.0,
            "provided": "ZYIBCZWVLDODOL-UHFFFAOYSA-N",
            "resolved": "ZYIBCZWVLDODOL-LURJTMIESA-N",
            "label": "1d;(8)",
            "label_status": "UNKNOWN",
            "contacts": "contact_residues=39",
            "outcome": "Inactive",
            "standard_uM": "145",
            "ki": "145000",
        },
        "410529": {
            "pdb_id": "2JAJ",
            "comp": "D20",
            "value_nM": 13000.0,
            "value_uM": 13.0,
            "provided": "XMBSMMCPKFDGEO-UHFFFAOYSA-N",
            "resolved": "XMBSMMCPKFDGEO-ZETCQYMHSA-N",
            "label": "2a;L-257",
            "label_status": "MATCH",
            "contacts": "contact_residues=40",
            "outcome": "Inactive",
            "standard_uM": "13",
            "ki": "13000",
        },
    }
    for row in rows:
        spec = expected[row["row_number"]]
        assert row["source_id"] == "BindingDB_direct"
        assert row["record_doi"] == "10.3109/14756366.2011.573480"
        assert row["record_pmid"] == "21740101"
        assert row["pdb_id"] == spec["pdb_id"]
        assert row["pdb_ligand_comp_id"] == spec["comp"]
        assert row["assay_type"] == "Ki"
        assert row["assay_relation"] == "="
        assert row["value_nM"] == spec["value_nM"]
        assert row["value_uM"] == spec["value_uM"]
        assert row["experimental_ph"] == 7.4
        assert row["experimental_temperature_c"] == 37.0
        assert "EXACT_EQUALITY_Ki_nM_VERIFIED" in row["unit_and_relation_status"]
        assert "IC50" in row["unit_and_relation_status"]
        assert spec["contacts"] in row["strict_3d_status"]
        assert "live and frozen CIF SHA256 identical" in row["strict_3d_status"]
        assert row["frozen_leakage_flags"] == []
        assert "P1-08" in row["leakage_status"]
        assert "CC BY 4.0" in row["license_status"]
        assert row["provided_inchikey"] == spec["provided"]
        assert row["resolved_s_inchikey"] == spec["resolved"]
        assert row["provided_inchikey_stereo_status"] == "UNSPECIFIED"
        assert row["provided_vs_structure_key_mismatch"] == "CONFLICT_UNSPECIFIED_VS_STRUCTURE_STEREO"
        assert row["provided_key_still_differs_from_s_structure_key"] is True
        assert row["live_public_structure_stereo_verdict"] == (
            "S_STRUCTURE_CORROBORATED_BY_LIVE_RCSB_CCD_3D_AND_PUBCHEM"
        )
        assert row["primary_2012_article_experimental_stereo_statement"] == "UNCONFIRMED"
        assert row["compound_label_primary_2012_fulltext_confirmed"] is False
        assert row["opposite_enantiomer_experimentally_proven"] is False
        assert row["reported_compound_labels"] == spec["label"]
        assert row["compound_label_status"] == spec["label_status"]
        assert row["pubchem_aid_outcome"] == spec["outcome"]
        assert row["pubchem_aid_standard_value_uM"] == spec["standard_uM"]
        assert row["pubchem_aid_ki_nM"] == spec["ki"]
        assert row["disposition"] == "DEV_ONLY_NOT_PROMOTED"
        assert row["g4_eligible_current_contract"] is False
        assert row["promotion_allowed"] is False
        assert row["actual_verified_formal_increment_ki"] == 0
        assert row["actual_verified_formal_increment_kd"] == 0
        assert row["dedup_group_id"] in {
            "G4GROUP:31649e5a97693745d6ff",
            "G4GROUP:5cfd1e4fbce6190a2090",
        }
    summary = evidence["stereochemistry_recheck_summary"]
    assert summary["rows_checked"] == 2
    assert summary["provided_key_stereo_unspecified_rows"] == 2
    assert summary["live_structure_stereo_s_corroborated_rows"] == 2
    assert summary["live_coordinate_cif_matches_frozen_rows"] == 2
    assert summary["primary_2012_article_experimental_stereo_confirmed_rows"] == 0
    assert summary["opposite_enantiomer_experimentally_proven_rows"] == 0
    assert summary["provided_vs_structure_conflict_unresolved_rows"] == 2
    assert summary["dev_only_not_promoted_rows"] == 2
    assert summary["new_formal_eligible_rows"] == 0
    assert summary["formal_eval_increment_ki"] == 0
    assert summary["formal_eval_increment_kd"] == 0


def test_route_decisions_separate_actual_zero_from_candidates() -> None:
    evidence = _read_evidence()
    routes = evidence["acquisition_route_decisions"]
    assert len(routes) == 13
    assert [row["route_id"] for row in routes] == [f"S258-R{i:02d}" for i in range(1, 14)]
    assert all(row["actual_verified_new_formal_Ki"] == 0 for row in routes)
    assert all(row["actual_verified_new_formal_Kd"] == 0 for row in routes)
    by_id = {row["route_id"]: row for row in routes}
    assert by_id["S258-R01"]["classification"] == "ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN"
    assert by_id["S258-R01"]["decision"] == "STOP_THIS_ARCHIVE_AND_MONITOR_FUTURE_RELEASE"
    assert by_id["S258-R02"]["classification"] == "ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN"
    assert by_id["S258-R03"]["classification"] == "CANDIDATE_REFERENCE_ONLY_ZERO_ACTUAL_GAIN"
    assert by_id["S258-R04"]["classification"] == "ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN"
    assert by_id["S258-R05"]["classification"] == "CANDIDATE_ONLY_UNQUANTIFIED_NOT_COUNTED"
    assert by_id["S258-R07"]["decision"].startswith("AUXILIARY_ONLY_NO_AFFINITY_GAIN")
    assert by_id["S258-R09"]["classification"] == "CANDIDATE_EVIDENCE_ROUTE_BLOCKED_UNRESOLVED"
    assert "UNKNOWN" in by_id["S258-R09"]["decision"]
    assert by_id["S258-R10"]["classification"] == "FROZEN_REFERENCE_EXCLUDED_NOT_COUNTED"
    assert by_id["S258-R11"]["classification"] == "CANDIDATE_ONLY_UNQUANTIFIED_ZERO_ACTUAL_GAIN"
    assert by_id["S258-R12"]["classification"] == "HYPOTHETICAL_EXISTING_DATA_ONLY_NOT_COUNTED"
    assert by_id["S258-R13"]["classification"] == "CONTRACT_CHANGE_DEPENDENT_HYPOTHETICAL_NOT_COUNTED"
    for row in routes:
        assert row["decision"]
        assert row["next_action_or_stop_criterion"]
        assert row["evidence_reference"]
        assert "CANDIDATE" in row["candidate_or_hypothetical_status"] or "HYPOTHETICAL" in row["candidate_or_hypothetical_status"] or "NO_" in row["candidate_or_hypothetical_status"] or "AUXILIARY" in row["candidate_or_hypothetical_status"] or "EXISTING" in row["candidate_or_hypothetical_status"]
    actual_summary = evidence["actual_vs_candidate_summary"]
    assert actual_summary["actual_verified_new_formal_Ki"] == 0
    assert actual_summary["actual_verified_new_formal_Kd"] == 0
    assert actual_summary["actual_verified_new_formal_total"] == 0
    assert actual_summary["actual_verified_official_Ki_count"] == 2
    assert actual_summary["actual_verified_official_Kd_count"] == 0
    assert actual_summary["official_shortfall_Ki"] == 198
    assert actual_summary["official_shortfall_Kd"] == 200
    assert actual_summary["newly_eligible_rows"] == 0
    assert actual_summary["dev_rows_promoted"] == 0
    assert actual_summary["no_evidence_backed_route_closes_g4_under_current_contract"] is True
    assert any("14_DEV_ROWS" in item or "DEV rows" in item for item in actual_summary["candidate_and_hypothetical_not_counted"])
    assert any("ChEMBL" in item for item in actual_summary["candidate_and_hypothetical_not_counted"])


def test_denominator_ledger_preserves_frozen_denominators_and_zero_actual_gain() -> None:
    evidence = _read_evidence()
    ledger = evidence["stage_denominator_ledger"]
    assert len(ledger) == 10
    assert [row["ledger_id"] for row in ledger] == [f"D{i:02d}" for i in range(1, 11)]
    assert all(row["actual_formal_Ki_gain"] == 0 and row["actual_formal_Kd_gain"] == 0 for row in ledger)
    by_id = {row["ledger_id"]: row for row in ledger}
    assert by_id["D01"]["denominator_count"] == 400
    assert "Ki 2" in by_id["D01"]["retained_or_verified_count"]
    assert "Kd 0" in by_id["D01"]["retained_or_verified_count"]
    assert by_id["D03"]["denominator_count"] == 2064
    assert "15 kept groups" in by_id["D03"]["retained_or_verified_count"]
    assert by_id["D04"]["denominator_count"] == 1
    assert by_id["D05"]["denominator_count"] == 2
    assert by_id["D06"]["denominator_count"] == 11057
    assert by_id["D07"]["denominator_count"] == 129
    assert by_id["D08"]["denominator_count"] == 22
    assert by_id["D09"]["denominator_count"] == 2
    assert by_id["D10"]["denominator_count"] == 0
    assert by_id["D10"]["status"] == "ZERO_ACTUAL_VERIFIED_NEW_FORMAL_GAIN"
    assert all(row["exclusion_reason_or_scope"] for row in ledger)


def test_csv_evidence_columns_rows_and_json_consistency() -> None:
    evidence = _read_evidence()
    cutoff_fields, cutoff_rows = _read_csv(CSV_NAMES[0])
    log_fields, log_rows = _read_csv(CSV_NAMES[1])
    candidate_fields, candidate_rows = _read_csv(CSV_NAMES[2])
    route_fields, route_rows = _read_csv(CSV_NAMES[3])
    ledger_fields, ledger_rows = _read_csv(CSV_NAMES[4])

    assert len(cutoff_rows) == len(evidence["source_version_cutoff_comparison"]) == 20
    assert len(log_rows) == evidence["live_source_check_policy"]["checks_performed"] == 22
    assert len(candidate_rows) == len(evidence["candidate_verification_rows"]) == 2
    assert len(route_rows) == len(evidence["acquisition_route_decisions"]) == 13
    assert len(ledger_rows) == len(evidence["stage_denominator_ledger"]) == 10
    assert {"comparison_id", "frozen_sha256", "live_sha256", "admissible_new_samples"} <= set(cutoff_fields)
    assert {"log_id", "requested_url", "http_status", "cache_path_relative_to_stage_2_5_8_cache", "response_sha256"} <= set(log_fields)
    assert {
        "row_number",
        "assay_relation",
        "unit_and_relation_status",
        "provided_vs_structure_key_mismatch",
        "live_public_structure_stereo_verdict",
        "primary_2012_article_experimental_stereo_statement",
        "compound_label_status",
        "disposition",
        "promotion_allowed",
    } <= set(candidate_fields)
    assert {"route_id", "route_group", "classification", "actual_verified_new_formal_Ki", "decision"} <= set(route_fields)
    assert {"ledger_id", "denominator_count", "exclusion_reason_or_scope", "actual_formal_Ki_gain"} <= set(ledger_fields)
    assert all(row["admissible_new_samples"] == "0" for row in cutoff_rows)
    assert all(row["actual_verified_new_formal_Ki"] == "0" for row in route_rows)
    assert all(row["actual_formal_Ki_gain"] == "0" for row in ledger_rows)
    assert len({row["route_id"] for row in route_rows}) == 13
    assert len({row["comparison_id"] for row in cutoff_rows}) == 20
    assert {row["row_number"] for row in candidate_rows} == {"410527", "410529"}
    # Log rows cover 7 BindingDB checks plus 15 public primary checks.
    assert sum(1 for row in log_rows if row["source_id"] == "BindingDB") == 6
    assert sum(1 for row in log_rows if row["source_id"] == "BindingDB_REST") == 1
    assert sum(1 for row in log_rows if row["source_id"] == "public_primary_sources") == 15
    assert all(len(row["response_sha256"]) == 64 for row in log_rows)


def test_markdown_evidence_has_required_safeguards_and_no_placeholders() -> None:
    text = MD_PATH.read_text(encoding="utf-8")
    assert len(text.splitlines()) >= 150
    for needle in (
        "Actual verified formal increment: Ki 0 / Kd 0",
        "Ki 2/200",
        "Kd 0/200",
        "G4/G6 BLOCKED",
        "locked_v1 absent",
        "11,057 new affinity data",
        "DEV_ONLY_NOT_PROMOTED",
        "UNCONFIRMED",
        "UNKNOWN",
        "0 Bytes / 1969",
        "ChEMBL final 15 groups were not re-aggregated",
        "2.5.7 @ 2026-12-28T04:50:47Z",
    ):
        assert needle in text, needle
    assert "TODO" not in text
    assert "TBD" not in text
    assert "1 @ None" not in text


def test_optional_local_cache_verification_skips_when_absent() -> None:
    module = load_audit_module()
    live_paths = [module.CACHE_ROOT / rel for rel in module.EXPECTED_LIVE_CACHE]
    if not all(path.is_file() for path in live_paths):
        pytest.skip("Stage 2.5.8 live source cache not present on this host")
    verification = module.verify_live_cache()
    assert len(verification) == len(module.EXPECTED_LIVE_CACHE) == 24
    assert all(len(item["sha256"]) == 64 for item in verification)


def test_optional_frozen_reference_cache_verification_skips_when_absent() -> None:
    module = load_audit_module()
    required = [
        module.FROZEN_CATALOG,
        module.FROZEN_DOWNLOAD_META,
        *(module.FROZEN_CIF_DIR / f"{pdb_id}.cif.gz" for pdb_id in module.EXPECTED_FROZEN_CIFS),
        *(module.PRIOR_SOURCE_CACHE / name for name in module.EXPECTED_PRIOR_SOURCE_CACHE),
    ]
    if not all(path.is_file() for path in required):
        pytest.skip("Frozen Stage 2.5.x reference cache not present on this host")
    verified = module.verify_frozen_reference_caches()
    assert set(verified) == {"bindingdb_catalog", "bindingdb_download_meta", "frozen_cifs", "prior_source_cache"}
    assert set(verified["frozen_cifs"]) == {"3I4A", "2JAJ"}
    assert len(verified["prior_source_cache"]) == len(module.EXPECTED_PRIOR_SOURCE_CACHE) == 9
    assert all(len(item["sha256"]) == 64 for item in verified["prior_source_cache"].values())
