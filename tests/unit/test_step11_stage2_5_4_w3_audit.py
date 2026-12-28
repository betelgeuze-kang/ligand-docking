#!/usr/bin/env python3
"""Tamper-resistance and position-uncertainty tests for Stage 2.5.4 W3."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

MODULE_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "docking_search_v2"
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

import step11_stage2_5_3_w3_audit as audit  # noqa: E402
import step11_stage2_5_4_w3_audit as position_audit  # noqa: E402


def _copy_evidence(tmp_path: Path) -> Path:
    dst = tmp_path / "w3"
    shutil.copytree(audit.DEFAULT_EVIDENCE_DIR, dst)
    return dst


def _run_cli(evidence_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(MODULE_DIR / "step11_stage2_5_3_w3_audit.py"),
            "--verify-only",
            "--output-dir",
            str(evidence_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def test_verify_committed_evidence_accepts_clean_copy(tmp_path):
    dst = _copy_evidence(tmp_path)
    evidence = audit.verify_committed_evidence(dst)
    assert evidence["approval_verification"]["real_data_gate"]["approved"] is False
    proc = _run_cli(dst)
    assert proc.returncode == 0, proc.stderr


def test_tamper_panel_summary_fresh9_fails_closed(tmp_path):
    dst = _copy_evidence(tmp_path)
    json_path = dst / "three_panel_control_audit.json"
    obj = _load_json(json_path)
    panel = obj["panel_summary"]["panels"]["stage2_5_2_fresh9"]
    panel.update(pass_pairs=9, fail_pairs=0, failure_ids=[])
    _write_json(json_path, obj)
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(dst)
    proc = _run_cli(dst)
    assert proc.returncode != 0
    assert "AuditError:" in proc.stderr


def test_tamper_ledger_n15_gate_pass_fails_closed(tmp_path):
    dst = _copy_evidence(tmp_path)
    json_path = dst / "three_panel_control_audit.json"
    obj = _load_json(json_path)
    row = next(r for r in obj["control_ledger"]["rows"] if r["pair_id"] == "N_15")
    row["gate_pass_recomputed"] = True
    _write_json(json_path, obj)
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(dst)
    proc = _run_cli(dst)
    assert proc.returncode != 0
    assert "AuditError:" in proc.stderr


def test_tamper_ledger_tsv_id_change_fails_closed(tmp_path):
    dst = _copy_evidence(tmp_path)
    tsv_path = dst / "control_recompute_ledger_31.tsv"
    tsv_path.write_bytes(tsv_path.read_bytes().replace(b"N_15", b"N_99"))
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(dst)
    proc = _run_cli(dst)
    assert proc.returncode != 0
    assert "AuditError:" in proc.stderr


def test_consistent_tamper_with_refreshed_old_hashes_still_fails_closed(tmp_path):
    dst = _copy_evidence(tmp_path)
    json_path = dst / "three_panel_control_audit.json"
    tsv_path = dst / "control_recompute_ledger_31.tsv"
    md_path = dst / "three_panel_control_audit.md"
    obj = _load_json(json_path)
    obj["panel_summary"]["panels"]["stage2_5_2_fresh9"].update(
        pass_pairs=9, fail_pairs=0, failure_ids=[]
    )
    row = next(r for r in obj["control_ledger"]["rows"] if r["pair_id"] == "N_15")
    row["gate_pass_recomputed"] = True
    tsv_bytes = audit._render_expected_tsv_bytes(
        obj["control_ledger"]["columns"], obj["control_ledger"]["rows"]
    )
    tsv_path.write_bytes(tsv_bytes)
    obj["control_ledger"]["ledger_tsv_sha256"] = audit.sha256_bytes(tsv_bytes)
    obj["outputs"]["ledger_tsv_sha256"] = audit.sha256_bytes(tsv_bytes)
    md_bytes = audit._render_markdown(obj).encode("utf-8")
    md_path.write_bytes(md_bytes)
    obj["outputs"]["evidence_md_sha256"] = audit.sha256_bytes(md_bytes)
    _write_json(json_path, obj)
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(dst)
    proc = _run_cli(dst)
    assert proc.returncode == 1
    assert "AuditError:" in proc.stderr


def test_stage2_5_3_cli_clean_exit_zero(tmp_path):
    dst = _copy_evidence(tmp_path)
    proc = _run_cli(dst)
    assert proc.returncode == 0, proc.stderr


def _new_copy(tmp_path: Path) -> Path:
    dst = tmp_path / "w3_254"
    shutil.copytree(position_audit.DEFAULT_EVIDENCE_DIR, dst)
    return dst


def _run_new_cli(evidence_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable, "-B",
            str(MODULE_DIR / "step11_stage2_5_4_w3_audit.py"),
            "--verify-only", "--output-dir", str(evidence_dir),
        ],
        capture_output=True, text=True, check=False,
    )


def _refresh_new_manifest(dst: Path) -> None:
    files = {
        name: (dst / name).read_bytes()
        for name in (
            "position_uncertainty_audit.json",
            "position_uncertainty_audit.md",
            "position_link_table.tsv",
            "counterexample_ledger.tsv",
        )
    }
    payload = position_audit._manifest_payload(files)
    (dst / "sha256_manifest.json").write_bytes(position_audit._json_bytes(payload))


def test_stage2_5_4_clean_evidence_and_cli_exit_zero():
    evidence = position_audit.verify_committed_evidence()
    assert evidence["status"] == "READY_FOR_CENTRAL_REVIEW"
    assert evidence["approval_verification"]["real_data_gate_approved"] is False
    assert evidence["approval_verification"]["real_approval_issued"] is False
    assert evidence["position_audit"]["counts"] == {
        "control_pairs": 31,
        "inventory_rows": 181,
        "candidate_call_rows": 75,
        "primary_selection_rows": 73,
        "role_alternative_rows": 2,
        "multi_position_pairs": 10,
        "multi_position_stable_pairs": 7,
        "ambiguous_pairs": 3,
        "decision_change_true_pairs": 4,
        "preserved_failures": 4,
    }
    proc = _run_new_cli(position_audit.DEFAULT_EVIDENCE_DIR)
    assert proc.returncode == 0, proc.stderr
    assert not list(position_audit.DEFAULT_EVIDENCE_DIR.glob("central_approval*.json"))
    assert (position_audit.DEFAULT_EVIDENCE_DIR / "position_uncertainty_audit.json").stat().st_size < 2 * 1024 * 1024


def test_zero_torch_import_clean():
    proc = subprocess.run(
        [
            sys.executable, "-B", "-c",
            "import sys; sys.modules['torch'] = None; sys.path.insert(0, "
            f"{str(MODULE_DIR)!r}); import step11_stage2_5_4_w3_audit as m; "
            "print(m.W2_POSITION_COMMIT)",
        ],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == position_audit.W2_POSITION_COMMIT


def test_position_tables_recompute_counts_rules_n15_p02_and_failures():
    pos = position_audit.load_position_snapshot()
    pa = audit.verify_panels(audit.load_panel_snapshot())
    result = position_audit.verify_position_tables(pos, pa)
    assert result["counts"]["control_pairs"] == 31
    assert result["counts"]["inventory_rows"] == 181
    assert result["counts"]["candidate_call_rows"] == 75
    assert result["site_rule_status_counts"] == {
        "NO_TARGET_LIGAND_NA": 6,
        "OK_MULTI_POSITION_STABLE": 7,
        "OK_UNIQUE_POSITION": 15,
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION": 3,
    }
    assert result["multi_position_stable_pair_ids"] == [
        "N_07", "N_10", "N_12", "N_16", "P_01", "P_02", "P_13"
    ]
    assert result["ambiguous_pair_ids"] == ["N_15", "P_09", "P_15"]
    assert result["decision_change_true_pair_ids"] == ["N_15", "P_02", "P_09", "P_15"]
    assert result["preserved_failure_pair_ids"] == ["N_10", "N_15", "P_02", "P_03"]
    n15 = result["n15_alternate_position"]
    assert n15["reference_site_2001"]["overlap"] == "0.514706"
    assert n15["reference_site_2001"]["raw_overlap"] == 0.5147058823529411
    assert n15["reference_site_2002"]["overlap"] == "0.000000"
    assert n15["reference_site_2002"]["raw_overlap"] == 0.0
    assert n15["reference_site_2001"]["query_contacts"] == 16
    assert n15["reference_site_2001"]["reference_contacts"] == 15
    assert n15["frozen_gate_pass"] is False
    assert n15["alternate_zero_does_not_override_failure"] is True
    p02 = result["p02_role_separation"]
    assert p02["primary_ligand_ccd"] == "NAP"
    assert p02["primary_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    assert p02["role_alternative_ligand_ccd"] == "FOL"
    assert p02["role_alternative_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert p02["role_alternative_is_target_ligand"] is False
    assert p02["official_gate_pass"] is False
    rows = {r["pair_id"]: r for r in result["position_link_rows"]}
    assert len(rows) == 31
    assert rows["P_02"]["role_alternative_present"] == "true"
    assert rows["P_02"]["role_alternative_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert rows["P_02"]["role_alternative_overlap"] == "0.872928"
    assert rows["N_15"]["n15_alt_position_note"].startswith(
        "2001=0.514706:SUPPORTED_DOMAIN_POCKET_OVERLAP;2002=0.000000:"
    )
    assert "0.5147058823529411" in rows["N_15"]["candidate_overlaps"]
    assert "0.0" in rows["N_15"]["candidate_overlaps"]


def test_position_table_mutations_block_missing_tampered_alternate_ambiguity_and_roles():
    pos = position_audit.load_position_snapshot()
    pa = audit.verify_panels(audit.load_panel_snapshot())
    cases = position_audit._table_mutations(pos)
    assert len(cases) == 10
    for case_id, mutation, expected_err, mutated_pos in cases:
        with pytest.raises(position_audit.base.AuditError) as exc:
            position_audit.verify_position_tables(mutated_pos, pa)
        assert expected_err in str(exc.value), f"{case_id}: {exc.value}"
        assert mutation


def test_position_tables_pinned_source_hash_manifest_tamper_blocks():
    pos = position_audit.load_position_snapshot()
    pos_bad = dict(pos)
    files = dict(pos["files"])
    _, link_rows = audit.parse_tsv(files["control_link_table.tsv"], "link")
    for row in link_rows:
        if row["pair_id"] == "N_15":
            row["gate_pass"] = "true"
    files["control_link_table.tsv"] = position_audit._tsv_bytes(
        position_audit.LINK_COLUMNS, link_rows
    )
    pos_bad["files"] = files
    pa = audit.verify_panels(audit.load_panel_snapshot())
    with pytest.raises(position_audit.base.AuditError):
        position_audit.verify_position_tables(pos_bad, pa)
    assert pos["manifest_verification"]["files_checked"] == 12
    assert pos["manifest_verification"]["mismatches"] == 0


def test_new_evidence_link_table_tamper_with_manifest_refresh_fails_closed(tmp_path):
    dst = _new_copy(tmp_path)
    tsv_path = dst / "position_link_table.tsv"
    lines = tsv_path.read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    pi = header.index("pair_id")
    gi = header.index("gate_pass")
    for i in range(1, len(lines)):
        parts = lines[i].split("\t")
        if parts[pi] == "N_15":
            parts[gi] = "true"
            lines[i] = "\t".join(parts)
    tsv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _refresh_new_manifest(dst)
    with pytest.raises(position_audit.base.AuditError):
        position_audit.verify_committed_evidence(dst)
    proc = _run_new_cli(dst)
    assert proc.returncode == 1
    assert "AuditError:" in proc.stderr


def test_new_evidence_ambiguous_deleted_with_manifest_refresh_fails_closed(tmp_path):
    dst = _new_copy(tmp_path)
    jp = dst / "position_uncertainty_audit.json"
    obj = _load_json(jp)
    obj["position_audit"]["ambiguous_pair_ids"] = ["P_09", "P_15"]
    _write_json(jp, obj)
    _refresh_new_manifest(dst)
    with pytest.raises(position_audit.base.AuditError):
        position_audit.verify_committed_evidence(dst)
    proc = _run_new_cli(dst)
    assert proc.returncode == 1


def test_new_evidence_counterexample_ledger_tamper_fails_closed(tmp_path):
    dst = _new_copy(tmp_path)
    ledger_path = dst / "counterexample_ledger.tsv"
    data = ledger_path.read_text(encoding="utf-8")
    lines = data.splitlines()
    header = lines[0].split("\t")
    bi = header.index("blocked")
    parts = lines[1].split("\t")
    parts[bi] = "false"
    lines[1] = "\t".join(parts)
    ledger_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _refresh_new_manifest(dst)
    with pytest.raises(position_audit.base.AuditError):
        position_audit.verify_committed_evidence(dst)
    proc = _run_new_cli(dst)
    assert proc.returncode == 1


def test_new_evidence_missing_link_table_and_old_evidence_tamper_block(tmp_path):
    dst = _new_copy(tmp_path)
    (dst / "position_link_table.tsv").unlink()
    with pytest.raises(position_audit.base.AuditError):
        position_audit.verify_committed_evidence(dst)
    # An altered old Stage 2.5.3 evidence directory must also block the 2.5.4 verifier.
    old = tmp_path / "old"
    shutil.copytree(audit.DEFAULT_EVIDENCE_DIR, old)
    jp = old / "three_panel_control_audit.json"
    obj = _load_json(jp)
    obj["panel_summary"]["panels"]["stage2_5_2_fresh9"].update(
        pass_pairs=9, fail_pairs=0, failure_ids=[]
    )
    _write_json(jp, obj)
    with pytest.raises(position_audit.base.AuditError):
        position_audit.verify_committed_evidence(
            position_audit.DEFAULT_EVIDENCE_DIR, old_evidence_dir=old
        )


def test_committed_evidence_manifest_and_ledger_contents():
    ev = position_audit.verify_committed_evidence()
    assert ev["position_link_table"]["rows"] == 31
    assert ev["counterexample_ledger"]["rows"] == 19
    assert ev["non_sealing_guards"]["official_K_preserved"] == 101
    assert ev["non_sealing_guards"]["G4_STATUS"] == "BLOCKED"
    assert ev["non_sealing_guards"]["G6_STATUS"] == "BLOCKED"
    assert ev["non_sealing_guards"]["vault_sealed"] is False
    assert all(v is False for v in ev["non_sealing_guards"]["claim_flags"].values())
    assert ev["protocol_reference"]["protocol_sha256"] == audit.PROTOCOL_SHA256
    assert ev["position_audit"]["pre_registration_rules"]["n15_transcript_note"].find("16 query contacts") >= 0
    assert ev["position_audit"]["rule_checks"]["position_omission_tamper_replacement_ambiguity_deletion_blocked"] is True
