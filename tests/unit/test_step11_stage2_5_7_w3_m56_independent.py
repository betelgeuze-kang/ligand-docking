#!/usr/bin/env python3
"""Stage 2.5.7 W3 independent M56 recomputation and tamper-resistance tests."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

MODULE_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "docking_search_v2"
REPO_ROOT = MODULE_DIR.parents[1]
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

import step11_stage2_5_7_w3_m56_independent as audit  # noqa: E402

OLD_W3_EVIDENCE = (
    REPO_ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step11_stage2_5_5"
    / "w3"
    / "step11_stage2_5_5_w3_audit.json"
)


def _copy_evidence(tmp_path: Path) -> Path:
    evdir = tmp_path / "evidence"
    if evdir.exists():
        shutil.rmtree(evdir)
    shutil.copytree(audit.EVIDENCE_DIR, evdir)
    return evdir


def _read_report(evdir: Path) -> dict:
    return audit.read_json(evdir / audit.EVIDENCE_JSON_NAME)


def _write_report(evdir: Path, report: dict, *, refresh_md: bool = False) -> None:
    audit.write_json(evdir / audit.EVIDENCE_JSON_NAME, report)
    if refresh_md:
        (evdir / audit.EVIDENCE_MD_NAME).write_text(audit._markdown_report(report), encoding="utf-8")
    _sync_manifest(evdir)


def _sync_manifest(evdir: Path) -> None:
    mpath = evdir / audit.MANIFEST_NAME
    manifest = audit.read_json(mpath)
    for name, meta in manifest["files"].items():
        data = (evdir / name).read_bytes()
        meta["bytes"] = len(data)
        meta["sha256"] = hashlib.sha256(data).hexdigest()
    audit.write_json(mpath, manifest)


def _mutate_tsv(evdir: Path, name: str, mutate) -> None:
    path = evdir / name
    lines = path.read_text(encoding="utf-8").splitlines()
    lines = mutate(lines)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _sync_manifest(evdir)


def _verify(evdir: Path, tmp_path: Path, *, check_raw: bool = False, require_local: bool = False) -> dict:
    return audit.verify_committed_evidence(
        evdir,
        tmp_path / "absent_local",
        require_local_detail_files=require_local,
        check_raw=check_raw,
    )


def test_import_zero_torch_and_no_w2_script_import():
    code = (
        "import sys; sys.modules['torch'] = None; "
        f"sys.path.insert(0, {str(MODULE_DIR)!r}); "
        "import step11_stage2_5_7_w3_m56_independent as a; "
        "assert a.SCHEMA_ID == 'step11_stage2_5_7_w3_m56_independent_v1'; "
        "assert a.OFFICIAL_K == 101; "
        "assert a.W2_PRE_REG_COMMIT == '4da9645015788d526658416db2e7c92f1bfa4626'; "
        "assert a.W2_SUBMISSION_COMMIT == 'fa609dae888336e0934662c78157ac05c1221c32'"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    source = Path(audit.__file__).read_text(encoding="utf-8")
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")):
            assert "step11_stage2_5_5_w2" not in stripped
    assert audit.W2_PRE_REG_SHA == "f39f96e3f4d1469cdadef1972dfb40cd3348682799bf554bae1f1b82a15e10c0"
    assert audit.OLD_W3_SHA == "4d8c6a09b938677a0556587baf48f96d24ad76298450058b4b5366de3ccfee01"
    assert audit.FROZEN_PROTOCOL_V2_2_SHA == "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"


def test_clean_committed_evidence_recomputes_raw_and_w2_without_trust(tmp_path):
    result = _verify(audit.EVIDENCE_DIR, tmp_path, check_raw=True)
    assert result["verified"] is True
    assert result["raw_recomputation_verified"] is True
    assert result["w2_pinned_commit_verified"] is True
    assert result["m56_invariants_verified"] is True
    assert result["old48_baseline_preserved"] is True
    assert result["preserved_w3_invariants_verified"] is True
    assert result["synthetic_fixture_isolated"] is True
    assert result["production_approval_status"] == "BLOCKED"
    assert result["production_approval_emitted"] is False
    assert result["integrity_and_scientific_approval_separated"] is True
    assert result["status"] == audit.REPORT_STATUS
    assert result["local_detail_files_verified"] == "skipped_ci_absent"
    agreement = result["w2_column_agreement"]
    assert agreement["pair_rows_checked"] == 8
    assert agreement["pair_fields_checked"] == 376
    assert agreement["position_rows_checked"] == 88
    assert agreement["position_fields_checked"] == 3872
    assert agreement["max_abs_metric_diff"] == 0.0
    assert agreement["all_match_within_1e_9"] is True
    assert (audit.EVIDENCE_DIR / audit.EVIDENCE_JSON_NAME).stat().st_size < 2 * 1024 * 1024
    report = _read_report(audit.EVIDENCE_DIR)
    if all((audit.LOCAL_DIR / entry["relative_path"]).is_file() for entry in report["local_detail_files"]):
        local_result = audit.verify_committed_evidence(
            require_local_detail_files=True, check_raw=False
        )
        assert local_result["local_detail_files_verified"] == "verified_all"
        assert local_result["local_detail_files_present"] == 31
        assert local_result["local_alignment_orig_files_verified"] >= 1
        assert local_result["local_alignment_ext_files_verified"] >= 1


def test_m56_independent_findings_and_old48_separation():
    report = _read_report(audit.EVIDENCE_DIR)
    counts = report["counts"]
    assert counts["pairs"] == 8
    assert counts["pdb_count"] == 16
    assert counts["unique_unordered_structure_pairs"] == 8
    assert counts["site_combinations_total"] == 88
    assert counts["selected_site_combinations"] == 88
    assert counts["rule_or_gate_pass_count"] == 6
    assert counts["expected_call_match_count"] == 4
    assert counts["failure_ids"] == ["M56_A02", "M56_N01"]
    assert counts["fail_count"] == 2
    assert len(report["raw_provenance"]["panel_sequence_rows"]) == 16
    assert report["raw_provenance"]["unique_panel_sequences"] == 15
    assert report["raw_provenance"]["prior_reference_records"] == 4775
    assert report["raw_provenance"]["prior_reference_exact_matches"] == {}
    assert report["raw_provenance"]["candidate_cif_hashes_verified_against_pinned_prereg"] is True
    assert report["raw_provenance"]["raw_site_inventory_verified_against_pinned_prereg"] is True
    assert report["raw_provenance"]["site_inventory_verified_count"] == 44
    assert report["raw_provenance"]["duplicate_sequence_groups"] == [["9OD1", "9OJ7"]]
    pair_results = report["m56_recomputed"]["pair_results"]
    position_rows = report["m56_recomputed"]["position_rows"]
    assert len(pair_results) == 8
    assert len(position_rows) == 88
    pre, _blobs = audit.load_pinned_w2()
    panel_id = pre["panel_id"]
    assert {(p["panel_id"], p["pair_id"]) for p in pair_results} == {
        (panel_id, p["pair_id"]) for p in pair_results
    }
    ledger_pairs = audit.read_tsv(audit.EVIDENCE_DIR / audit.PAIR_LEDGER_NAME)
    ledger_positions = audit.read_tsv(audit.EVIDENCE_DIR / audit.POSITION_LEDGER_NAME)
    assert all(r["recomputed_independently"] == "True" for r in ledger_pairs)
    assert all(r["recomputed_independently"] == "True" for r in ledger_positions)
    assert all(r["synthetic_only"] == "False" for r in ledger_pairs + ledger_positions)
    assert all(r["production_evidence"] == "True" for r in ledger_pairs + ledger_positions)
    by_id = {p["pair_id"]: p for p in pair_results}
    assert set(by_id) == {
        "M56_A01", "M56_A02", "M56_A03", "M56_P01",
        "M56_P02", "M56_P03", "M56_N01", "M56_N02",
    }
    for pid in ("M56_A02", "M56_N01"):
        assert by_id[pid]["gate_pass"] is False
    for pid in ("M56_A01", "M56_A03", "M56_P01", "M56_P02"):
        assert by_id[pid]["gate_pass"] is True
        assert by_id[pid]["observed_call"] == "UNRESOLVED_DATA"
        assert by_id[pid]["observed_status"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    for pid in ("M56_N02",):
        assert by_id[pid]["observed_call"] == "NO_DOMAIN_HIT"
        assert by_id[pid]["gate_pass"] is True
        assert by_id[pid]["domain_hit"] is False
    for pid in ("M56_A01", "M56_A03", "M56_N02", "M56_P03"):
        assert by_id[pid]["expected_call_matched"] is True
    assert by_id["M56_P03"]["observed_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert by_id["M56_P03"]["observed_status"] == "OK_UNIQUE_POSITION"
    assert by_id["M56_A02"]["observed_status"] == "OK_MULTI_POSITION_STABLE"
    assert by_id["M56_N01"]["observed_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    assert by_id["M56_N01"]["observed_status"] == "OK_UNIQUE_POSITION"
    for pid, selected_n in (
        ("M56_A01", 2), ("M56_A02", 16), ("M56_A03", 50), ("M56_P01", 9),
        ("M56_P02", 8), ("M56_P03", 1), ("M56_N01", 1), ("M56_N02", 1),
    ):
        selected = [r for r in position_rows if r["pair_id"] == pid and r["selected_for_primary"]]
        assert len(selected) == selected_n
    ambiguity_structures = {(p["query_pdb"], p["reference_pdb"]) for p in pair_results}
    assert len(ambiguity_structures) == 8
    old_baseline = report["old48_baseline"]
    assert report["source_commits"] == {
        "pre_registration": "4da9645015788d526658416db2e7c92f1bfa4626",
        "submission": "fa609dae888336e0934662c78157ac05c1221c32",
        "w1_fixed": "e13237da390345bd036bb4d7e83cf05d351318ce",
        "w2_final": "fa609dae888336e0934662c78157ac05c1221c32",
        "w3_base": "3fb440b00be186bf7fe8e6db7f6cd8e641b1cac2",
    }
    assert old_baseline["combined_total_pairs"] == 48
    assert old_baseline["combined_pass_pairs"] == 40
    assert old_baseline["combined_fail_pairs"] == 8
    assert old_baseline["old31_pass_pairs"] == 27
    assert old_baseline["old31_failure_ids"] == ["N_10", "N_15", "P_02", "P_03"]
    assert old_baseline["prior17_pass_pairs"] == 13
    assert old_baseline["prior17_failure_ids"] == ["A_01", "A_02", "N_03", "S_03"]
    actual_old_sha = hashlib.sha256(OLD_W3_EVIDENCE.read_bytes()).hexdigest()
    assert actual_old_sha == old_baseline["sha256"] == audit.OLD_W3_SHA
    old_evidence = audit.read_json(OLD_W3_EVIDENCE)
    assert old_evidence["combined_summary"]["pass_pairs"] == 40
    assert old_evidence["combined_summary"]["fail_pairs"] == 8
    assert old_evidence["combined_summary"]["old31_failure_ids"] == ["N_10", "N_15", "P_02", "P_03"]
    assert old_evidence["combined_summary"]["new17_failure_ids"] == ["A_01", "A_02", "N_03", "S_03"]
    assert old_evidence["old31_summary"]["pass_pairs"] == 27
    assert old_evidence["new17_summary"]["positions"] == 96
    assert old_evidence["new17_summary"]["selected_positions"] == 89
    assert old_evidence["ledger_rows_count"] == 48
    preserved = report["preserved_w3_invariants"]
    assert preserved["official_K_preserved"] == 101
    assert preserved["roster_293_preserved"] is True
    assert preserved["corrected_clear_198_preserved"] is True
    assert preserved["structural_pb_pass_82_preserved"] is True
    assert preserved["clear_and_pb_pass_37_preserved"] is True
    assert preserved["four_hp7_unknown_preserved"] is True
    w3_inv = preserved["w3_invariants"]
    assert w3_inv["counts"]["roster"] == 293
    assert w3_inv["counts"]["corrected_clear_198"] == 198
    assert w3_inv["counts"]["structural_pb_pass"] == 82
    assert w3_inv["counts"]["corrected_clear_and_pb_pass_37"] == 37
    assert preserved["protocol_v2_2"]["preserved"] is True
    assert preserved["protocol_v2_2"]["sha256"] == audit.FROZEN_PROTOCOL_V2_2_SHA
    guards = preserved["non_sealing_guards"]
    assert guards["G4_STATUS"] == "BLOCKED"
    assert guards["G6_STATUS"] == "BLOCKED"
    assert guards["vault_sealed"] is False
    assert guards["STAGE2_TRAINING_AUTHORIZED"] is False
    assert guards["new_criterion_application_authorized"] is False
    assert all(flag is False for flag in guards["claim_flags"].values())
    assert report["scientific_approval_status"] == "BLOCKED"
    assert report["approval_status"] == "BLOCKED"
    assert report["production_approval_emitted"] is False
    assert report["central_approval_received"] is False
    assert report["production_dataset_contains_synthetic_rows"] is False
    assert report["synthetic_fixture_isolated"] is True
    assert report["old_48_preserved_separately"] is True
    assert report["old_48_modified"] is False
    assert report["production_approval_gate"]["status"] == "BLOCKED"
    assert report["production_approval_gate"]["production_approval_emitted"] is False
    assert report["synthetic_positive_gate"]["production_evidence"] is False
    assert report["synthetic_positive_gate"]["synthetic_only"] is True
    assert report["synthetic_positive_gate"]["positive_success_path"]["status"] == "PASS_SYNTHETIC_REVIEW_ONLY"
    # Old 48 ledger, M55 17-pair ledger and M56 8-pair ledger remain physically separate.
    pair_ledger = ledger_pairs
    position_ledger = ledger_positions
    assert panel_id == "stage2_5_6_w2_independent_ambiguity_cross_target_v1"
    assert {r["panel_id"] for r in pair_ledger} == {panel_id}
    assert {r["panel_id"] for r in position_ledger} == {panel_id}
    assert panel_id not in {
        "stage2_5_old13", "stage2_5_1_new9", "stage2_5_2_fresh9",
        "stage2_5_4_w2_independent_multiposition_v1",
        "stage2_5_5_w2_independent_multiposition_v1",
    }
    assert len({(r["panel_id"], r["pair_id"]) for r in pair_ledger}) == 8
    assert len({(r["panel_id"], r["pair_id"], r["pair_position_id"]) for r in position_ledger}) == 88
    m55 = report["m55_baseline"]
    assert m55["pairs"] == 17 and m55["pdb_count"] == 21
    assert m55["site_combinations_total"] == 134 and m55["selected_site_combinations"] == 104
    assert m55["rule_or_gate_pass_count"] == 15 and m55["expected_call_match_count"] == 13
    assert m55["failure_ids"] == ["M55_N03", "M55_U01"]
    assert m55["m05_supported_of_selected"] == "2/12"
    assert m55["m06_supported_of_selected"] == "1/6"
    assert m55["ambiguity_control_ids"] == ["M55_A01", "M55_A02"]
    assert m55["ambiguity_control_structures"] == ["4LUF", "4LUH"]
    assert m55["ambiguity_control_target_ligands"] == ["LMR", "MLI"]
    assert m55["ambiguity_control_same_structure_pair_distinct_ligands"] is True
    assert m55["ambiguity_control_unique_structure_pairs"] == 1
    assert m55["unique_sequences"] == 17
    assert m55["unique_unordered_structure_pairs"] == 13
    assert m55["prior_reference_records"] == 4775
    assert m55["sha256"] == audit.OLD_M55_SHA
    assert m55["modified"] is False and m55["old48_separate"] is True
    inv = report["m56_invariants"]
    assert inv["old48_baseline_independently_reverified"] is True
    assert inv["m55_panel_preserved"] is True
    assert inv["synthetic_positive_gate_pass"] is True
    assert inv["synthetic_positive_fixture_isolated"] is True
    sep = report["panel_separation"]
    assert sep["forbidden_reuse_checks_all_empty"] is True
    assert sep["m56_vs_old48_pair_intersection"] == []
    assert sep["m56_vs_old48_composite_pair_intersection"] == []
    assert sep["m56_vs_old48_pdb_intersection"] == []
    assert sep["m56_vs_old48_sequence_intersection"] == []
    assert sep["m56_vs_m55_pair_intersection"] == []
    assert sep["m56_vs_m55_composite_pair_intersection"] == []
    assert sep["m56_vs_m55_pdb_intersection"] == []
    assert sep["m56_vs_m55_sequence_intersection"] == []
    assert sep["m56_vs_m55_panel_id_equal"] is False
    assert sep["old48_pair_count"] == 48
    assert sep["old48_pdb_count"] == 80
    assert sep["m56_unique_sequence_count"] == 15
    assert sep["old48_old31_sequence_overlap_checked_via_w2_prereg_audit"] is True
    assert report["m55_preserved_separately"] is True
    assert report["m55_modified"] is False


def test_committed_artifacts_hashes_and_no_absolute_paths():
    report = _read_report(audit.EVIDENCE_DIR)
    manifest = audit.read_json(audit.EVIDENCE_DIR / audit.MANIFEST_NAME)
    assert set(manifest["files"]) == {
        audit.EVIDENCE_JSON_NAME, audit.EVIDENCE_MD_NAME,
        audit.POSITION_LEDGER_NAME, audit.PAIR_LEDGER_NAME,
    }
    for name, meta in manifest["files"].items():
        path = audit.EVIDENCE_DIR / name
        assert hashlib.sha256(path.read_bytes()).hexdigest() == meta["sha256"]
        assert path.stat().st_size == meta["bytes"]
        text = path.read_text(encoding="utf-8")
        assert "/home/" not in text and "/Users/" not in text and "/tmp/" not in text
    assert report["ledger_columns"] == audit.LEDGER_COLUMNS
    assert report["pair_ledger_columns"] == audit.PAIR_LEDGER_COLUMNS
    assert report["ledger_rows_count"] == 88
    assert report["pair_ledger_rows_count"] == 8
    assert len(report["alignment_inputs"]) == 8
    assert len({(x["panel_id"], x["pair_id"]) for x in report["alignment_inputs"]}) == 8
    assert len(report["local_detail_files"]) == 31
    assert report["local_detail_files_count"] == 31
    for entry in report["local_detail_files"]:
        rel = Path(entry["relative_path"])
        assert not rel.is_absolute() and ".." not in rel.parts
    assert len(report["raw_provenance"]["candidate_cif_files"]) == 16
    md_text = (audit.EVIDENCE_DIR / audit.EVIDENCE_MD_NAME).read_text(encoding="utf-8")
    assert "Rule/gate pass: 6; expected-label match: 4" in md_text
    assert "M56_A02, M56_N01" in md_text
    assert "Production/scientific approval: `BLOCKED`" in md_text


def test_local_detail_files_verified_and_mismatch_path_escape_fail_closed(tmp_path):
    report = _read_report(audit.EVIDENCE_DIR)
    evdir = _copy_evidence(tmp_path / "base")
    result = _verify(evdir, tmp_path / "base", check_raw=False)
    assert result["local_detail_files_verified"] == "skipped_ci_absent"
    with pytest.raises(audit.AuditError, match="required local detail"):
        _verify(evdir, tmp_path / "base", check_raw=False, require_local=True)

    # A listed detail file with altered bytes fails even when manifest hash is synced.
    first = report["local_detail_files"][0]
    case_dir = tmp_path / "case_file"
    ev_file = _copy_evidence(case_dir)
    ldir = case_dir / "local"
    fpath = ldir / first["relative_path"]
    fpath.parent.mkdir(parents=True, exist_ok=True)
    fpath.write_bytes(b"tampered local alignment bytes")
    with pytest.raises(audit.AuditError, match="local detail file bytes/hash mismatch"):
        audit.verify_committed_evidence(ev_file, ldir, require_local_detail_files=False, check_raw=False)

    # A tampered local manifest fails closed.
    case_dir = tmp_path / "case_manifest_hash"
    ev_manifest = _copy_evidence(case_dir)
    ldir_manifest = case_dir / "local"
    ldir_manifest.mkdir(parents=True)
    actual_manifest = audit.LOCAL_DIR / audit.LOCAL_DETAIL_MANIFEST_NAME
    if actual_manifest.is_file():
        (ldir_manifest / audit.LOCAL_DETAIL_MANIFEST_NAME).write_bytes(actual_manifest.read_bytes() + b" ")
        with pytest.raises(audit.AuditError, match="local detail manifest hash mismatch"):
            audit.verify_committed_evidence(
                ev_manifest, ldir_manifest, require_local_detail_files=False, check_raw=False
            )

    # A matching local manifest with missing listed files fails closed.
    case_dir = tmp_path / "case_missing_detail"
    ev_missing = _copy_evidence(case_dir)
    ldir_missing = case_dir / "local"
    ldir_missing.mkdir(parents=True)
    local_manifest_payload = {
        "panel_id": report["panel_id"],
        "files": report["local_detail_files"],
    }
    audit.write_json(ldir_missing / audit.LOCAL_DETAIL_MANIFEST_NAME, local_manifest_payload)
    synced_report = _read_report(ev_missing)
    synced_report["local_detail_manifest_sha256"] = audit.sha256_file(
        ldir_missing / audit.LOCAL_DETAIL_MANIFEST_NAME
    )
    _write_report(ev_missing, synced_report)
    with pytest.raises(audit.AuditError, match="local detail manifest listed file absent"):
        audit.verify_committed_evidence(
            ev_missing, ldir_missing, require_local_detail_files=False, check_raw=False
        )

    # Path escape in committed report fails closed.
    case_dir = tmp_path / "case_escape"
    ev_escape = _copy_evidence(case_dir)
    escaped_report = _read_report(ev_escape)
    escaped_report["local_detail_files"][0]["relative_path"] = "../outside_alignment.tsv"
    _write_report(ev_escape, escaped_report)
    with pytest.raises(audit.AuditError, match="path escape/absolute path rejected"):
        audit.verify_committed_evidence(
            ev_escape, case_dir / "absent", require_local_detail_files=False, check_raw=False
        )


def test_tamper_file_hash_and_manifest_mismatch_fail_closed(tmp_path):
    case_dir = tmp_path / "file_changed"
    evdir = _copy_evidence(case_dir)
    path = evdir / audit.EVIDENCE_JSON_NAME
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(audit.AuditError, match="committed file hash/bytes mismatch"):
        _verify(evdir, case_dir, check_raw=False)

    case_dir = tmp_path / "manifest_changed"
    evdir = _copy_evidence(case_dir)
    mpath = evdir / audit.MANIFEST_NAME
    manifest = audit.read_json(mpath)
    manifest["files"][audit.EVIDENCE_JSON_NAME]["sha256"] = "0" * 64
    audit.write_json(mpath, manifest)
    with pytest.raises(audit.AuditError, match="committed file hash/bytes mismatch"):
        _verify(evdir, case_dir, check_raw=False)


def test_tamper_evidence_and_manifest_hash_simultaneous_fails_independent_recompute(tmp_path):
    evdir = _copy_evidence(tmp_path)
    report = _read_report(evdir)
    report["counts"]["rule_or_gate_pass_count"] = 16
    report["m56_recomputed"]["counts"]["rule_or_gate_pass_count"] = 16
    _write_report(evdir, report, refresh_md=True)
    with pytest.raises(audit.AuditError):
        _verify(evdir, tmp_path, check_raw=True)


def test_tamper_ledger_missing_duplicate_panel_mix_and_synthetic_fails_closed(tmp_path):
    pair_syn_idx = audit.PAIR_LEDGER_COLUMNS.index("synthetic_only")

    def drop_last(lines: list[str]) -> list[str]:
        return lines[:-1]

    def duplicate_last(lines: list[str]) -> list[str]:
        return lines + [lines[-1]]

    def mix_old_panel_last(lines: list[str]) -> list[str]:
        fields = lines[-1].split("\t")
        fields[0] = "stage2_5_old13"
        return lines[:-1] + ["\t".join(fields)]

    def mark_synthetic_last(lines: list[str]) -> list[str]:
        fields = lines[-1].split("\t")
        fields[pair_syn_idx] = "True"
        return lines[:-1] + ["\t".join(fields)]

    cases = [
        ("position_missing", audit.POSITION_LEDGER_NAME, drop_last),
        ("pair_missing", audit.PAIR_LEDGER_NAME, drop_last),
        ("position_duplicate", audit.POSITION_LEDGER_NAME, duplicate_last),
        ("pair_duplicate", audit.PAIR_LEDGER_NAME, duplicate_last),
        ("position_panel_mix", audit.POSITION_LEDGER_NAME, mix_old_panel_last),
        ("pair_panel_mix", audit.PAIR_LEDGER_NAME, mix_old_panel_last),
        ("pair_synthetic_mix", audit.PAIR_LEDGER_NAME, mark_synthetic_last),
    ]
    for case_name, ledger_name, mutate in cases:
        case_dir = tmp_path / case_name
        evdir = _copy_evidence(case_dir)
        _mutate_tsv(evdir, ledger_name, mutate)
        with pytest.raises(audit.AuditError):
            _verify(evdir, case_dir, check_raw=False)


def test_tamper_approval_forgery_and_report_flags_fail_closed(tmp_path):
    mutations = [
        ("forged_approval", lambda r: r.__setitem__("production_approval", {"approved": True})),
        ("set_approved", lambda r: r.__setitem__("scientific_approval_status", "APPROVED")),
        ("emitted_true", lambda r: r.__setitem__("production_approval_emitted", True)),
        ("central_true", lambda r: r.__setitem__("central_approval_received", True)),
        ("synthetic_mix_flag", lambda r: r.__setitem__("production_dataset_contains_synthetic_rows", True)),
        (
            "gate_forged",
            lambda r: (
                r["production_approval_gate"].__setitem__("status", "APPROVED"),
                r["production_approval_gate"].__setitem__("production_approval_emitted", True),
            ),
        ),
    ]
    for name, mutate in mutations:
        case_dir = tmp_path / name
        evdir = _copy_evidence(case_dir)
        report = _read_report(evdir)
        mutate(report)
        _write_report(evdir, report)
        with pytest.raises(audit.AuditError):
            _verify(evdir, case_dir, check_raw=False)


def test_tamper_old_baseline_protocol_guards_and_pins_fail_closed(tmp_path):
    mutations = [
        ("old_baseline", lambda r: r["old48_baseline"].__setitem__("combined_pass_pairs", 41)),
        ("official_k", lambda r: r["preserved_w3_invariants"]["non_sealing_guards"].__setitem__("official_K", 100)),
        ("protocol_sha", lambda r: r["preserved_w3_invariants"]["protocol_v2_2"].__setitem__("sha256", "0" * 64)),
        ("vault_sealed", lambda r: r["non_sealing_guards"].__setitem__("vault_sealed", True)),
        ("w2_pin", lambda r: r["w2_pins"].__setitem__("w2_pre_registration_commit", "0" * 40)),
        ("w2_sha", lambda r: r["w2_pins"].__setitem__("w2_pre_registration_sha256", "0" * 64)),
    ]
    for name, mutate in mutations:
        case_dir = tmp_path / name
        evdir = _copy_evidence(case_dir)
        report = _read_report(evdir)
        mutate(report)
        _write_report(evdir, report)
        with pytest.raises(audit.AuditError):
            _verify(evdir, case_dir, check_raw=False)


def test_tamper_markdown_and_manifest_panel_scope_fail_closed(tmp_path):
    case_dir = tmp_path / "md"
    evdir = _copy_evidence(case_dir)
    md_path = evdir / audit.EVIDENCE_MD_NAME
    md_path.write_text(md_path.read_text(encoding="utf-8") + "\ntampered\n", encoding="utf-8")
    _sync_manifest(evdir)
    with pytest.raises(audit.AuditError, match="committed markdown differs"):
        _verify(evdir, case_dir, check_raw=False)

    case_dir = tmp_path / "scope"
    evdir = _copy_evidence(case_dir)
    report = _read_report(evdir)
    report["scope"] = "synthetic_only_review_not_production"
    _write_report(evdir, report)
    with pytest.raises(audit.AuditError, match="production scope mismatch"):
        _verify(evdir, case_dir, check_raw=False)


def test_synthetic_positive_success_path_and_production_mixing_rejected():
    rows = audit.build_synthetic_positive_fixture()
    approval = audit.build_synthetic_success_approval()
    positive = audit.verify_approval_ledger(
        rows, approval, expected_pin_sha256=audit.SYNTHETIC_FIXTURE_SHA256, mode="synthetic"
    )
    assert positive["status"] == "PASS_SYNTHETIC_REVIEW_ONLY"
    assert positive["row_count"] == 8
    assert positive["production_approval_emitted"] is False
    assert positive["production_evidence"] is False
    assert positive["composite_key_unique"] is True
    with pytest.raises(audit.AuditError, match="production scientific approval is BLOCKED"):
        audit.verify_approval_ledger(
            rows, approval, expected_pin_sha256=audit.SYNTHETIC_FIXTURE_SHA256, mode="production"
        )
    mixed = copy.deepcopy(rows)
    mixed[0]["synthetic_only"] = False
    with pytest.raises(audit.AuditError, match="real/production row mixed"):
        audit.verify_approval_ledger(
            mixed, approval, expected_pin_sha256=audit.SYNTHETIC_FIXTURE_SHA256, mode="synthetic"
        )
    duplicate = rows + [copy.deepcopy(rows[0])]
    duplicate[0]["synthetic_positive_row"] = 0
    with pytest.raises(audit.AuditError, match="exactly 8 rows|duplicate or missing"):
        audit.verify_approval_ledger(
            duplicate, approval, expected_pin_sha256=audit.SYNTHETIC_FIXTURE_SHA256, mode="synthetic"
        )
    forged = dict(approval)
    forged["decision"] = "APPROVE_PRODUCTION"
    with pytest.raises(audit.AuditError, match="approval decision invalid or forged"):
        audit.verify_approval_ledger(
            rows, forged, expected_pin_sha256=audit.SYNTHETIC_FIXTURE_SHA256, mode="synthetic"
        )
    with pytest.raises(audit.AuditError, match="synthetic row mixed into production evidence"):
        audit.production_approval_gate(rows, supplied_approval=approval)
    real_rows = audit.read_json(audit.EVIDENCE_DIR / audit.EVIDENCE_JSON_NAME)["m56_recomputed"]["pair_results"]
    gate = audit.production_approval_gate(real_rows, supplied_approval=approval)
    assert gate["status"] == "BLOCKED"
    assert gate["production_approval_emitted"] is False
    assert gate["scientific_approval_status"] == "BLOCKED"
    assert gate["supplied_approval_status"] == "BLOCKED_UNSUPPORTED_PRODUCTION_APPROVAL_RECORD"


def test_cli_check_exit_zero_and_tampered_exit_one(tmp_path):
    evdir = _copy_evidence(tmp_path / "cli_ok")
    proc = subprocess.run(
        [
            sys.executable,
            str(MODULE_DIR / "step11_stage2_5_7_w3_m56_independent.py"),
            "--check",
            "--skip-raw-check",
            "--evidence-dir",
            str(evdir),
            "--work-dir",
            str(tmp_path / "cli_ok" / "absent_local"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    payload = json.loads(proc.stdout)
    assert payload["verification"]["verified"] is True

    bad_dir = tmp_path / "cli_bad"
    bad_ev = _copy_evidence(bad_dir)
    _mutate_tsv(bad_ev, audit.PAIR_LEDGER_NAME, lambda lines: lines[:-1])
    proc_bad = subprocess.run(
        [
            sys.executable,
            str(MODULE_DIR / "step11_stage2_5_7_w3_m56_independent.py"),
            "--check",
            "--skip-raw-check",
            "--evidence-dir",
            str(bad_ev),
            "--work-dir",
            str(bad_dir / "absent_local"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_bad.returncode == 1
    payload_bad = json.loads(proc_bad.stdout)
    assert payload_bad["verified"] is False
    assert payload_bad["error"]
