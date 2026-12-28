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


def _make_isolated_root(
    base: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    include_w2: bool,
) -> Path:
    """Build an isolated frozen-evidence root with real Git history access."""
    source_evidence = Path(audit.DEFAULT_EVIDENCE_DIR)
    root = base / ("integration_root" if include_w2 else "saved_like_root")
    root.mkdir()
    git_dir = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--absolute-git-dir"],
        text=True,
    ).strip()
    (root / ".git").write_text(f"gitdir: {git_dir}\n", encoding="utf-8")
    for commit, rel_path, _sha, _size in audit.FROZEN_EVIDENCE_FILES:
        if not include_w2 and "/w2/" in rel_path:
            continue
        data = audit.git_object_bytes(commit, rel_path)
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    evidence_target = root / audit.EVIDENCE_DIR_REL
    shutil.copytree(source_evidence, evidence_target)
    monkeypatch.setattr(audit, "ROOT", root)
    monkeypatch.setattr(audit, "DEFAULT_EVIDENCE_DIR", evidence_target)
    return root


@pytest.fixture
def isolated_integration_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return _make_isolated_root(tmp_path, monkeypatch, include_w2=True)


@pytest.fixture
def saved_like_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return _make_isolated_root(tmp_path, monkeypatch, include_w2=False)


def test_integration_environment_local_copy_provenance_reproduces_11_diffs(
    isolated_integration_root: Path,
):
    stored_path = audit.DEFAULT_EVIDENCE_DIR / audit.JSON_NAME
    before_sha = hashlib.sha256(stored_path.read_bytes()).hexdigest()
    stored = json.loads(stored_path.read_text(encoding="utf-8"))
    stored_entries = stored["pinned_commits"]["frozen_evidence_files"]
    assert len(stored_entries) == 16
    saved_states = [entry["local_copy"] for entry in stored_entries]
    assert saved_states[:11] == ["absent_on_branch"] * 11
    assert saved_states[11:] == ["present_and_matching"] * 5

    observation = audit.verify_frozen_evidence_local_copies()
    assert observation["saved_branch_local_copy_counts"] == {
        "absent_on_branch": 11,
        "present_and_matching": 5,
    }
    assert observation["verification_environment_local_copy_counts"] == {
        "present_and_matching": 16
    }
    observed = [
        entry["verification_environment_local_copy"]
        for entry in observation["entries"]
    ]
    assert observed == ["present_and_matching"] * 16

    # Reproduce central diff.log independently: conflating saved-branch state
    # with the integration environment's file presence yields exactly the same
    # 11 local_copy diffs, all on W2 files that were absent when 2.5.8 was saved.
    legacy_diff_json_paths = [
        f"/pinned_commits/frozen_evidence_files/{index}/local_copy"
        for index, (saved, host) in enumerate(zip(saved_states, observed))
        if saved != host
    ]
    assert legacy_diff_json_paths == [
        f"/pinned_commits/frozen_evidence_files/{index}/local_copy"
        for index in range(11)
    ]
    assert len(legacy_diff_json_paths) == 11
    assert all("/w2/" in stored_entries[index]["path"] for index in range(11))
    assert all(
        entry["saved_branch_local_copy"]
        == stored_entries[index]["local_copy"]
        for index, entry in enumerate(observation["entries"])
    )

    result = audit.verify_committed_evidence(
        audit.DEFAULT_EVIDENCE_DIR, audit.DEFAULT_RAW_DIR, check_recompute=True
    )
    assert result["verified"] is True
    assert result["deterministic_recompute_verified"] is True
    assert result["stored_pinned_provenance_full_field_verified"] is True
    assert result["saved_branch_local_copy_provenance"]["snapshot_commit"] == (
        audit.COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT
    )
    assert result["saved_branch_local_copy_provenance"]["counts"] == {
        "absent_on_branch": 11,
        "present_and_matching": 5,
    }
    assert result["local_copy_environment"]["saved_branch_snapshot_commit"] == (
        audit.COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT
    )
    assert result["local_copy_environment"]["saved_branch_local_copy_counts"] == {
        "absent_on_branch": 11,
        "present_and_matching": 5,
    }
    assert (
        result["local_copy_environment"][
            "verification_environment_local_copy_counts"
        ]
        == {"present_and_matching": 16}
    )
    assert (
        result["local_copy_environment"][
            "all_extant_copies_match_pinned_git_blobs"
        ]
        is True
    )
    # Fresh payload matches frozen stored JSON exactly in the integration
    # environment; the runtime observation is not injected into the payload.
    fresh = audit.build_audit_payload(audit.DEFAULT_RAW_DIR)
    assert fresh == stored
    assert hashlib.sha256(stored_path.read_bytes()).hexdigest() == before_sha


def test_saved_branch_local_copy_state_spoof_fails_closed(
    isolated_integration_root: Path,
    tmp_path: Path,
):
    source = Path(audit.DEFAULT_EVIDENCE_DIR)
    mutations = [
        ("spoof_absent_as_present", 0, "present_and_matching"),
        ("spoof_present_as_absent", 11, "absent_on_branch"),
    ]
    for label, index, forged_value in mutations:
        evdir = tmp_path / label
        shutil.copytree(source, evdir)
        payload = json.loads((evdir / audit.JSON_NAME).read_text(encoding="utf-8"))
        payload["pinned_commits"]["frozen_evidence_files"][index][
            "local_copy"
        ] = forged_value
        _write_json(evdir, payload)
        with pytest.raises(
            audit.AuditError,
            match="stored pinned_commits provenance differs",
        ):
            audit.verify_committed_evidence(
                evdir, audit.DEFAULT_RAW_DIR, check_recompute=False
            )
        with pytest.raises(
            audit.AuditError,
            match="stored pinned_commits provenance differs",
        ):
            audit.verify_committed_evidence(
                evdir, audit.DEFAULT_RAW_DIR, check_recompute=True
            )

    # Any other stored provenance field mutation also fails closed without
    # relying on optional full recomputation.
    evdir_sha = tmp_path / "tampered_sha"
    shutil.copytree(source, evdir_sha)
    payload_sha = json.loads((evdir_sha / audit.JSON_NAME).read_text(encoding="utf-8"))
    payload_sha["pinned_commits"]["frozen_evidence_files"][3]["sha256"] = "0" * 64
    _write_json(evdir_sha, payload_sha)
    with pytest.raises(audit.AuditError, match="stored pinned_commits provenance differs"):
        audit.verify_committed_evidence(
            evdir_sha, audit.DEFAULT_RAW_DIR, check_recompute=False
        )

    evdir_missing_key = tmp_path / "missing_provenance_key"
    shutil.copytree(source, evdir_missing_key)
    payload_missing = json.loads(
        (evdir_missing_key / audit.JSON_NAME).read_text(encoding="utf-8")
    )
    payload_missing["pinned_commits"]["frozen_evidence_files"][0].pop("verified")
    _write_json(evdir_missing_key, payload_missing)
    with pytest.raises(audit.AuditError, match="stored pinned_commits provenance differs"):
        audit.verify_committed_evidence(
            evdir_missing_key, audit.DEFAULT_RAW_DIR, check_recompute=False
        )


def test_local_frozen_copy_tamper_missing_and_path_escape_fail_closed(
    isolated_integration_root: Path,
    tmp_path: Path,
):
    root = Path(audit.ROOT)
    rel_path = audit.FROZEN_EVIDENCE_FILES[0][1]
    target = root / rel_path
    original = target.read_bytes()

    # Modified bytes of an extant saved-branch-absent W2 copy.
    target.write_bytes(original + b"tampered\n")
    try:
        with pytest.raises(audit.AuditError, match="local frozen evidence copy modified"):
            audit.verify_committed_evidence(
                audit.DEFAULT_EVIDENCE_DIR, audit.DEFAULT_RAW_DIR, check_recompute=False
            )
    finally:
        target.write_bytes(original)

    # Non-regular file at a frozen path.
    target.unlink()
    target.mkdir()
    try:
        with pytest.raises(audit.AuditError, match="not a regular file"):
            audit.verify_pins_and_frozen_evidence()
    finally:
        target.rmdir()
        target.write_bytes(original)

    # Symlink path escape with matching bytes outside the isolated root.
    outside = tmp_path / "outside_copy.tsv"
    outside.write_bytes(original)
    target.unlink()
    target.symlink_to(outside)
    try:
        with pytest.raises(audit.AuditError, match="path escape|symlink"):
            audit.verify_committed_evidence(
                audit.DEFAULT_EVIDENCE_DIR, audit.DEFAULT_RAW_DIR, check_recompute=False
            )
    finally:
        target.unlink()
        target.write_bytes(original)

    # Parent-directory symlink escape.
    w2_dir = target.parent
    backup_dir = tmp_path / "w2_backup"
    w2_dir.rename(backup_dir)
    w2_dir.symlink_to(backup_dir, target_is_directory=True)
    try:
        with pytest.raises(audit.AuditError, match="path escape|symlink"):
            audit.verify_pins_and_frozen_evidence()
    finally:
        w2_dir.unlink()
        backup_dir.rename(w2_dir)

    # Missing file in a partially present frozen copy group.
    target.unlink()
    try:
        with pytest.raises(audit.AuditError, match="missing"):
            audit.verify_pins_and_frozen_evidence()
    finally:
        target.write_bytes(original)

    # Explicit lexical path-escape validation.
    with pytest.raises(audit.AuditError, match="path escape"):
        audit._safe_frozen_local_path(root, "../outside")
    with pytest.raises(audit.AuditError, match="path escape"):
        audit._safe_frozen_local_path(root, "/tmp/absolute")


def test_saved_branch_present_local_copy_missing_fails_closed(
    saved_like_root: Path,
):
    result = audit.verify_committed_evidence(
        audit.DEFAULT_EVIDENCE_DIR, audit.DEFAULT_RAW_DIR, check_recompute=False
    )
    assert result["verified"] is True
    assert result["saved_branch_local_copy_provenance"]["counts"] == {
        "absent_on_branch": 11,
        "present_and_matching": 5,
    }
    assert result["local_copy_environment"][
        "verification_environment_local_copy_counts"
    ] == {"absent_in_verification_environment": 11, "present_and_matching": 5}
    target = (
        Path(audit.ROOT) / audit.FROZEN_EVIDENCE_FILES[11][1]
    )
    original = target.read_bytes()
    target.unlink()
    try:
        with pytest.raises(
            audit.AuditError,
            match="missing for saved-branch-present",
        ):
            audit.verify_committed_evidence(
                audit.DEFAULT_EVIDENCE_DIR, audit.DEFAULT_RAW_DIR, check_recompute=False
            )
    finally:
        target.write_bytes(original)



@pytest.mark.parametrize("name", [
    audit.PANEL_TSV_NAME, audit.LIGAND_TSV_NAME, audit.COPY_TSV_NAME, audit.REPORT_MD_NAME,
])
def test_rehashed_export_must_match_recomputation(tmp_path, name):
    evdir = _copy_evidence(tmp_path)
    (evdir / name).write_bytes(b"unrelated")
    _sync_manifest(evdir)
    with pytest.raises(audit.AuditError, match="export differs"):
        audit.verify_committed_evidence(evdir, audit.DEFAULT_RAW_DIR, check_recompute=True)
