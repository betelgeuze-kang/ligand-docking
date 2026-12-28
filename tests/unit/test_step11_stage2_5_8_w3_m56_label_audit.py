#!/usr/bin/env python3
"""Stage 2.5.8 W3 M56_A02 / M56_N01 expected-label audit tests."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

MODULE_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "docking_search_v2"
REPO_ROOT = MODULE_DIR.parents[1]
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

import step11_stage2_5_8_w3_m56_label_audit as audit  # noqa: E402


@pytest.fixture(scope="module")
def evidence() -> dict:
    return json.loads((audit.DEFAULT_EVIDENCE_DIR / audit.JSON_NAME).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def pinned_context() -> tuple[dict, dict, dict]:
    pin_info = audit.verify_pins_and_frozen_evidence()
    blobs = pin_info.pop("_blobs")
    pre_reg = audit.load_preregistration(blobs)
    raw_info = audit.verify_raw_cif_inputs(audit.DEFAULT_RAW_DIR, pre_reg)
    structures = {}
    for pdb_id in ("33GZ", "33HA", "36EO", "12FO"):
        entry = raw_info["files"][pdb_id]
        structures[pdb_id] = audit.parse_structure(
            Path(entry["path"]), pdb_id, entry
        )
    return pre_reg, raw_info, structures


def _copy_evidence(tmp_path: Path) -> Path:
    target = tmp_path / "evidence"
    shutil.copytree(audit.DEFAULT_EVIDENCE_DIR, target)
    return target


def _sync_manifest(evdir: Path) -> None:
    manifest_path = evdir / audit.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for item in manifest["artifacts"]:
        path = evdir / item["path"]
        data = path.read_bytes()
        item["bytes"] = len(data)
        item["sha256"] = hashlib.sha256(data).hexdigest()
    manifest_path.write_bytes(audit.canonical_json_bytes(manifest))


def _write_json(evdir: Path, payload: dict) -> None:
    (evdir / audit.JSON_NAME).write_bytes(audit.canonical_json_bytes(payload))
    _sync_manifest(evdir)


def test_import_zero_torch_and_no_forbidden_sealing():
    script = (
        "import sys; sys.modules['torch']=None; "
        "import step11_stage2_5_8_w3_m56_label_audit as m; "
        "print(m.DEFAULTS if hasattr(m,'DEFAULTS') else m.DEFAULT_RAW_DIR)"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(MODULE_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    out = subprocess.check_output([sys.executable, "-c", script], text=True, env=env)
    assert "step11_stage2_5_6" in out
    assert not (REPO_ROOT / "locked_v1").exists()
    guards = audit._non_sealing_guards()
    assert guards["vault_sealed"] is False
    assert guards["STAGE2_TRAINING_AUTHORIZED"] is False
    assert guards["G4_STATUS"] == "BLOCKED"
    assert guards["G6_STATUS"] == "BLOCKED"


def test_verify_committed_evidence_full_deterministic_recompute():
    result = audit.verify_committed_evidence(
        audit.DEFAULT_EVIDENCE_DIR, audit.DEFAULT_RAW_DIR, check_recompute=True
    )
    assert result["verified"] is True
    assert result["deterministic_recompute_verified"] is True
    assert result["artifact_count"] == 6
    assert result["production_approval_status"] == "BLOCKED"
    assert result["status"] == "AUDIT_COMPLETE_PROPOSALS_ONLY_PRODUCTION_APPROVAL_BLOCKED"


def test_evidence_preserves_denominator_and_separates_stages(evidence):
    assert evidence["actual_approval_emitted"] is False
    assert evidence["production_approval_status"] == "BLOCKED"
    den = evidence["panel_denominator_preservation"]
    assert den["pair_count"] == 8
    assert den["position_count"] == 88
    assert den["unique_composite_pair_keys"] == 8
    assert den["unique_composite_position_keys"] == 88
    assert den["a02_position_count"] == 16
    assert den["n01_position_count"] == 1
    assert den["input_2_5_6_preserved"]["rows"] == {"pairs": 8, "positions": 88}
    assert den["input_2_5_6_preserved"]["not_modified"] is True
    assert den["frozen_2_5_7_consistency"]["a02_16_and_n01_1_positions_preserved"] is True
    assert set(den["per_pair_outcomes"]) == set(audit.ALL_PANEL_PAIRS)
    assert sum(v["selected_site_combination_count"] for v in den["per_pair_outcomes"].values()) == 88
    lineage = evidence["stage_lineage"]
    assert lineage["input_panel_2_5_6"]["prereg_commit"] == audit.COMMIT_W2_PREREG
    assert lineage["input_panel_2_5_6"]["submission_commit"] == audit.COMMIT_W2_SUBMISSION
    assert lineage["recomputation_2_5_7"]["w2_commit"] == audit.COMMIT_W2_RECOMPUTE
    assert lineage["recomputation_2_5_7"]["w3_commit"] == audit.COMMIT_W3_RECOMPUTE
    assert evidence["pinned_commits"]["frozen_evidence_all_verified"] is True
    assert evidence["raw_input_verification"]["all_present_and_hash_verified"] is True


def test_a02_and_n01_independent_conclusions_and_proposals(evidence):
    a02 = evidence["case_audits"]["M56_A02"]
    n01 = evidence["case_audits"]["M56_N01"]
    assert a02["expected_primary_call"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    assert a02["observed_primary_call_independent"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert a02["all_16_pairs_supported"] is True
    assert a02["supported_pair_count"] == 16
    assert a02["all_within_structure_copies_equivalent"] is True
    assert a02["distinct_binding_site_count_after_copy_equivalence"] == 1
    assert a02["multi_position_ambiguity_criterion_met"] is False
    assert a02["site_combinations_total"] == 16
    assert a02["site_combinations_evaluated"] == 16
    assert a02["copy_equivalence"]["inside_structure_copies_complete"] is True

    assert n01["expected_primary_call"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    assert n01["observed_primary_call_independent"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    assert n01["pocket_overlap_min"] == pytest.approx(0.1330049261083744)
    assert n01["pocket_overlap_max"] == pytest.approx(0.917098445595855)
    target = n01["target_pair_metrics"]
    assert target["pocket_overlap"] == pytest.approx(0.23423423423423423)
    assert target["aligned_both_contact_count"] == 6
    assert target["pocket_overlap_3A_residue_jaccard"] == pytest.approx(0.09090909090909091)
    assert n01["curated_pair_count"] == 4
    assert len(n01["curated_ligand_pairs"]) == 4
    assert n01["co_bound_ligand_inter_proximity"]["12FO_GCP_vs_A1DI4"]["heavy_atom_pairs_within_3A"] == 0
    assert n01["co_bound_ligand_inter_proximity"]["12FO_GCP_vs_A1DI4"]["heavy_atom_pairs_within_5A"] == 1
    assert n01["co_bound_ligand_inter_proximity"]["36EO_A1DNN_vs_GDP"]["heavy_atom_pairs_within_3A"] == 0
    assert n01["co_bound_ligand_inter_proximity"]["36EO_A1DNN_vs_GDP"]["heavy_atom_pairs_within_5A"] == 1

    by_case = {p["case"]: p for p in evidence["audit_proposals"]}
    assert by_case["M56_A02"]["proposal"] == "RECONSIDER_EXPECTED_LABEL"
    assert by_case["M56_N01"]["proposal"] == "RECONSIDER_EXPECTED_LABEL"
    assert by_case["M56_A02"]["basis_classification"] != by_case["M56_N01"]["basis_classification"]
    hold = evidence["evidence_priority_and_hold_conditions"]["hold_conditions_status"]
    assert hold["triggered_conditions"] == []
    assert hold["judgment_hold_recommended"] is False
    assert evidence["counterexample_self_checks"]["all_fail_closed"] is True
    assert all(item["fail_closed"] for item in evidence["counterexample_self_checks"]["checks"])


def test_tsv_artifacts_and_report_match_denominator(evidence):
    panel = audit.parse_tsv_bytes((audit.DEFAULT_EVIDENCE_DIR / audit.PANEL_TSV_NAME).read_bytes())
    ligand = audit.parse_tsv_bytes((audit.DEFAULT_EVIDENCE_DIR / audit.LIGAND_TSV_NAME).read_bytes())
    copy_rows = audit.parse_tsv_bytes((audit.DEFAULT_EVIDENCE_DIR / audit.COPY_TSV_NAME).read_bytes())
    assert len(panel) == 8
    assert {r["pair_id"] for r in panel} == set(audit.ALL_PANEL_PAIRS)
    assert sum(int(r["selected_site_combination_count"]) for r in panel) == 88
    assert len(ligand) == 20
    assert {r["case"] for r in ligand} == {"M56_A02", "M56_N01"}
    assert len(copy_rows) == 12
    assert {r["structure_pdb"] for r in copy_rows} == {"33GZ", "33HA"}
    assert all(r["copied_chain_alignment_length"] for r in copy_rows)
    report = (audit.DEFAULT_EVIDENCE_DIR / audit.REPORT_MD_NAME).read_text(encoding="utf-8")
    assert "2.5.6" in report and "2.5.7" in report and "2.5.8" in report
    assert "RECONSIDER_EXPECTED_LABEL" in report
    assert "8" in report and "88" in report
    assert "3Å-residue Jaccard" in report


def test_raw_cif_hash_and_missing_file_fail_closed(tmp_path):
    pre_reg = audit.load_preregistration(audit.verify_pins_and_frozen_evidence()["_blobs"])
    raw_info = audit.verify_raw_cif_inputs(audit.DEFAULT_RAW_DIR, pre_reg)
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    for pdb_id, expected in audit.RAW_CIF_FILES.items():
        shutil.copy2(audit.DEFAULT_RAW_DIR / expected["filename"], raw_dir / expected["filename"])
    corrupted = raw_dir / audit.RAW_CIF_FILES["33GZ"]["filename"]
    data = bytearray(corrupted.read_bytes())
    data[0] ^= 0x01
    corrupted.write_bytes(bytes(data))
    with pytest.raises(audit.AuditError, match="sha256 mismatch|byte count mismatch"):
        audit.verify_raw_cif_inputs(raw_dir, pre_reg)
    corrupted.unlink()
    with pytest.raises(audit.AuditError, match="raw CIF file missing"):
        audit.verify_raw_cif_inputs(raw_dir, pre_reg)
    assert raw_info["all_present_and_hash_verified"] is True


def test_site_mapping_swap_and_missing_site_fail_closed(pinned_context):
    pre_reg, _raw_info, structures = pinned_context
    tampered = copy.deepcopy(pre_reg)
    a02_row = next(r for r in tampered["panel_roster"] if r["pair_id"] == "M56_A02")
    original = list(a02_row["query_site_keys"])
    a02_row["query_site_keys"] = [original[0]] * len(original)
    with pytest.raises(audit.AuditError):
        audit.validate_preregistration_sites(tampered, structures)
    # Swapping a site key with another structure's key must also fail closed.
    tampered2 = copy.deepcopy(pre_reg)
    a02_row2 = next(r for r in tampered2["panel_roster"] if r["pair_id"] == "M56_A02")
    n01_row2 = next(r for r in tampered2["panel_roster"] if r["pair_id"] == "M56_N01")
    a02_row2["query_site_keys"] = list(n01_row2["query_site_keys"]) + original[1:]
    with pytest.raises(audit.AuditError):
        audit.validate_preregistration_sites(tampered2, structures)
    # Deleting a site key is a missing raw mapping, not a silent pass.
    tampered3 = copy.deepcopy(pre_reg)
    n01_row3 = next(r for r in tampered3["panel_roster"] if r["pair_id"] == "M56_N01")
    n01_row3["query_site_keys"] = []
    with pytest.raises(audit.AuditError):
        audit.validate_preregistration_sites(tampered3, structures)
    # Existing correct mapping passes unchanged.
    result = audit.validate_preregistration_sites(pre_reg, structures)
    assert result["M56_A02"]["query"]["parsed_site_keys_match"] is True
    assert result["M56_N01"]["reference"]["parsed_site_keys_match"] is True


def test_manifest_and_report_tamper_fail_closed(tmp_path):
    evdir = _copy_evidence(tmp_path)
    report = evdir / audit.REPORT_MD_NAME
    report.write_text(report.read_text(encoding="utf-8") + "\ntamper\n", encoding="utf-8")
    with pytest.raises(audit.AuditError, match="manifest artifact hash/bytes mismatch"):
        audit.verify_committed_evidence(evdir, audit.DEFAULT_RAW_DIR, check_recompute=False)
    # Re-sync manifest then mutate JSON semantics; deterministic recomputation catches it.
    _sync_manifest(evdir)
    payload = json.loads((evdir / audit.JSON_NAME).read_text(encoding="utf-8"))
    payload["audit_proposals"][0]["proposal"] = "RETAIN_EXPECTED_LABEL_BASIS"
    payload["audit_proposals"][0]["new_label_approved"] = True
    _write_json(evdir, payload)
    assert audit.verify_committed_evidence(
        evdir, audit.DEFAULT_RAW_DIR, check_recompute=False
    )["verified"] is True
    with pytest.raises(audit.AuditError, match="deterministic independent recomputation"):
        audit.verify_committed_evidence(evdir, audit.DEFAULT_RAW_DIR, check_recompute=True)


def test_protocol_and_guard_tamper_fail_closed(tmp_path):
    evdir = _copy_evidence(tmp_path)
    payload = json.loads((evdir / audit.JSON_NAME).read_text(encoding="utf-8"))
    payload["production_approval_status"] = "APPROVED"
    _write_json(evdir, payload)
    with pytest.raises(audit.AuditError, match="production approval status is not BLOCKED"):
        audit.verify_committed_evidence(evdir, audit.DEFAULT_RAW_DIR, check_recompute=False)

    evdir2 = tmp_path / "evidence2"
    shutil.copytree(audit.DEFAULT_EVIDENCE_DIR, evdir2)
    payload2 = json.loads((evdir2 / audit.JSON_NAME).read_text(encoding="utf-8"))
    payload2["actual_approval_emitted"] = True
    _write_json(evdir2, payload2)
    with pytest.raises(audit.AuditError, match="actual approval emitted"):
        audit.verify_committed_evidence(evdir2, audit.DEFAULT_RAW_DIR, check_recompute=False)

    evdir3 = tmp_path / "evidence3"
    shutil.copytree(audit.DEFAULT_EVIDENCE_DIR, evdir3)
    protocol = evdir3 / audit.AUDIT_PROTOCOL_REL
    protocol.write_text(protocol.read_text(encoding="utf-8") + "\ntamper\n", encoding="utf-8")
    _sync_manifest(evdir3)
    with pytest.raises(audit.AuditError, match="audit protocol SHA-256 mismatch"):
        audit.verify_committed_evidence(evdir3, audit.DEFAULT_RAW_DIR, check_recompute=False)


def test_denominator_composite_key_and_row_tamper_fail_closed(pinned_context):
    _pre, _raw, _structures = pinned_context
    pin_info = audit.verify_pins_and_frozen_evidence()
    blobs = pin_info["_blobs"]
    pair_256 = audit.parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pair_results.tsv"]
    )
    pos_256 = audit.parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/position_results.tsv"]
    )
    pair_257_w2 = audit.parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/recomputed_pair_results.tsv"]
    )
    pos_257_w2 = audit.parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/recomputed_position_ledger.tsv"]
    )
    pair_257_w3 = audit.parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3/step11_stage2_5_7_w3_m56_pair_ledger.tsv"]
    )
    pos_257_w3 = audit.parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3/step11_stage2_5_7_w3_m56_position_ledger.tsv"]
    )
    # Duplicate composite key across panels must fail.
    dup = [dict(r) for r in pair_256]
    dup[1]["pair_id"] = dup[0]["pair_id"]
    with pytest.raises(audit.AuditError):
        audit.validate_panel_denominator(
            dup, pos_256, pair_256, pos_256, pair_256, pos_256, {}
        )
    # Missing row must fail.
    with pytest.raises(audit.AuditError):
        audit.validate_panel_denominator(
            pair_256[:-1], pos_256, pair_256, pos_256, pair_256, pos_256, {}
        )
    # Swapped panel_ID labels between rows must be rejected by composite key check.
    swapped = [dict(r) for r in pair_256]
    swapped[0]["pair_id"], swapped[1]["pair_id"] = swapped[1]["pair_id"], swapped[0]["pair_id"]
    with pytest.raises(audit.AuditError):
        audit.validate_panel_denominator(
            swapped, pos_256, pair_256, pos_256, pair_256, pos_256, {}
        )
    # Duplicate position composite key must fail.
    pos_dup = [dict(r) for r in pos_256]
    pos_dup[1]["pair_position_id"] = pos_dup[0]["pair_position_id"]
    pos_dup[1]["pair_id"] = pos_dup[0]["pair_id"]
    with pytest.raises(audit.AuditError):
        audit.validate_panel_denominator(
            pair_256, pos_dup, pair_257_w2, pos_257_w2, pair_257_w3, pos_257_w3, {}
        )
    # Positive path with genuine frozen rows succeeds.
    out = audit.validate_panel_denominator(
        pair_256, pos_256, pair_257_w2, pos_257_w2, pair_257_w3, pos_257_w3, {}
    )
    assert out["pair_count"] == 8 and out["position_count"] == 88
