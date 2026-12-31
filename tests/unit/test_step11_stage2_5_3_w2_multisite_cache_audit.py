"""Portable tests for the Stage 2.5.3 W2 multisite/cache/path audit.

Synthetic tests cover the registered site-selection, primary-conformer,
duplicate, annotation, cache-integrity, and path-manifest rules without any
private molecular cache.  Committed-evidence validation is CI-safe; the one
full final-manifest receipt check skips when local work artifacts are absent.
"""

from __future__ import annotations

import copy
import csv
import hashlib
import json
from collections.abc import Sequence
from itertools import permutations
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / "benchmarks" / "docking_search_v2"
sys.path.insert(0, str(B))
try:
    import step11_stage2_5_3_w2_multisite_cache_audit as audit
finally:
    sys.path.pop(0)

E = audit.EVIDENCE_DIR
PRE = E / "pre_registration.json"
PROTOCOL = E / "SITE_SELECTION_PROTOCOL.ko.md"
SUMMARY = E / "pocket_audit_summary.json"
MANIFEST = E / "sha256_manifest.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _tsv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def _atom(name: str, altloc: str, occupancy: float, coord: tuple[float, float, float],
          element: str = "C") -> audit.AtomRecord:
    return audit.AtomRecord(name, altloc, occupancy, element, coord)


def _raw_instance(
    *,
    pdb_id: str = "TEST",
    chain: str = "A",
    label_chain: str = "A",
    seq: str = "100",
    label_seq: str = "100",
    ccd: str = "LIG",
    altloc_set: str = "",
    coords: tuple[tuple[float, float, float], ...] = (
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
    ),
    occupancy_all_zero: bool = False,
    annotation_site_ids: tuple[str, ...] = (),
) -> audit.RawInstance:
    labels = tuple(altloc_set.split(",")) if altloc_set else ("",)
    heavy = () if occupancy_all_zero else coords
    return audit.RawInstance(
        pdb_id=pdb_id,
        model_index=0,
        auth_asym_id=chain,
        label_asym_id=label_chain,
        ccd=ccd,
        auth_seq_id=str(seq),
        ins_code="",
        label_seq_id=str(label_seq),
        altloc_labels=labels,
        altloc_set=altloc_set,
        occupancy_min=0.0 if occupancy_all_zero else 1.0,
        occupancy_max=0.0 if occupancy_all_zero else 1.0,
        all_atom_count=4,
        heavy_atom_count=4,
        legacy_heavy_atom_count=4,
        has_carbon=True,
        legacy_eligible=True,
        primary_altloc="" if occupancy_all_zero else (labels[0] if labels != ("",) else ""),
        primary_heavy=heavy,
        primary_heavy_count=0 if occupancy_all_zero else len(heavy),
        primary_carbon_present=not occupancy_all_zero,
        occupancy_all_zero=occupancy_all_zero,
        legacy_heavy=coords,
        annotation_site_ids=annotation_site_ids,
    )


def _site(site_id: str, annotations: tuple[str, ...] = ()) -> audit.PhysicalSite:
    inst = _raw_instance(annotation_site_ids=annotations)
    return audit.PhysicalSite(
        site_id=site_id,
        pdb_id="TEST",
        ccd="LIG",
        members=(inst,),
        representative=inst,
        annotation_site_ids=annotations,
        annotation_details=(),
        primary_heavy=np.asarray(inst.primary_heavy, dtype=float),
        primary_heavy_count=inst.primary_heavy_count,
        primary_carbon_present=True,
    )


def _cache_payload():
    rules = audit._cache_rules()
    ref_hash = audit.sha256_text("MAAAA")
    inputs = {
        "sorted_alt_pair_keys": [["1ABC", ref_hash]],
        "cif_actual_sha256_by_pdb_id": {"1ABC": "b" * 64},
        "reference_sequence_sha256_by_reference_hash": {ref_hash: ref_hash},
    }
    results = {
        "1ABC": {
            "alt_pdb_id": "1ABC",
            "cif_path": "/tmp/1ABC.cif.gz",
            "expected_sha256": "b" * 64,
            "actual_sha256": "b" * 64,
            "sha_ok": True,
            "parse_error": None,
            "reference_sequences": {
                ref_hash: {
                    "strict_matching_chain_auth_ids": ["A"],
                    "tolerant_matching_chain_auth_ids": ["A"],
                }
            },
        }
    }
    payload = audit.build_cache_payload_from_results(
        rules=rules,
        inputs=inputs,
        results_by_pdb=results,
        n_alt_rows=1,
        elapsed_seconds=0.1,
    )
    return rules, inputs, results, payload


def test_zero_torch_import_and_non_sealing_guard(monkeypatch, tmp_path):
    import step11_stage2_5_w2_pocket_audit as old_pocket_audit
    from tests.unit._vault_test_fixtures import (
        make_isolated_pre_sealing_vault,
        patch_hardcoded_locked_v1_path,
        subprocess_locked_v1_redirect_snippet,
    )

    iso_vault = make_isolated_pre_sealing_vault(tmp_path)
    redirect = subprocess_locked_v1_redirect_snippet("_old", iso_vault / "locked_v1")
    code = (
        "import sys; sys.modules['torch'] = None; "
        f"sys.path.insert(0, {str(B)!r}); "
        "import step11_stage2_5_w2_pocket_audit as _old; "
        "import step11_stage2_5_3_w2_multisite_cache_audit as m; "
        f"{redirect}"
        "g = m.non_sealing_guard(); "
        "assert g['stage253_w2_evidence_only'] is True; "
        "assert g['central_approval_artifact_issued'] is False; "
        "print('ZERO_TORCH_OK')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "ZERO_TORCH_OK" in proc.stdout
    patch_hardcoded_locked_v1_path(monkeypatch, old_pocket_audit, iso_vault / "locked_v1")
    guard = audit.non_sealing_guard()
    assert guard["locked_v1_exists"] is False
    assert guard["vault_sealed"] is False
    assert guard["STAGE2_TRAINING_AUTHORIZED"] is False
    assert guard["G4_STATUS"] == "BLOCKED"
    assert guard["G6_STATUS"] == "BLOCKED"
    assert all(value is False for value in guard["claim_flags"].values())
    assert guard["stage253_w2_evidence_only"] is True
    assert guard["central_approval_artifact_issued"] is False


def test_pre_registration_locked_and_required_outputs_present():
    assert _sha256(PRE) == audit.PRE_REG_SHA
    assert _sha256(PROTOCOL) == audit.PROTOCOL_SHA
    pre = _json(PRE)
    assert pre["schema_id"] == "betelgeuze.step11_stage2_5_3_w2_site_cache_preregistration/1.0.0"
    assert pre["outputs"] == audit.OUTPUTS
    assert pre["frozen_control_panel"]["total_pairs"] == 31
    assert pre["frozen_control_panel"]["total_pass"] == 27
    assert pre["frozen_control_panel"]["total_fail"] == 4
    assert pre["hard_constraints"]["official_31_pair_decisions_unchanged"] is True
    assert pre["hard_constraints"]["independent_validation_requires_separate_future_protocol"] is True
    assert pre["hard_constraints"]["G4_STATUS"] == "BLOCKED"
    assert pre["hard_constraints"]["G6_STATUS"] == "BLOCKED"
    assert pre["hard_constraints"]["claim_flags_all_false"] is True

    actual = {p.name for p in E.iterdir() if p.is_file()}
    assert actual == set(audit.OUTPUTS)
    for name in audit.OUTPUTS:
        assert (E / name).stat().st_size < 2 * 1024 * 1024


def test_frozen_baseline_hashes_unchanged():
    pre = _json(PRE)
    baseline = pre["frozen_baseline_sha256"]
    assert len(baseline) == 15
    for relpath, expected in baseline.items():
        path = ROOT / relpath
        assert path.is_file(), relpath
        assert _sha256(path) == expected["sha256"], relpath
        assert path.stat().st_size == expected["bytes"], relpath


def test_committed_manifest_covers_all_evidence_files():
    manifest = _json(MANIFEST)
    assert manifest["schema_id"] == "stage253_sha256_manifest_v1"
    assert manifest["manifest_self_excluded"] is True
    assert manifest["pre_registration_sha256"] == audit.PRE_REG_SHA
    assert manifest["protocol_sha256"] == audit.PROTOCOL_SHA
    assert manifest["counts"] == {
        "evidence_output_files": 12,
        "frozen_inputs": 14,
        "control_cifs": 60,
        "frozen_alt_cifs": 2179,
        "work_artifacts": 1,
    }
    manifest_names = set()
    for entry in manifest["files"]:
        assert entry["path_scope"] == "repo_relative"
        path = ROOT / entry["path"]
        assert path.is_file(), entry["path"]
        assert _sha256(path) == entry["sha256"]
        assert path.stat().st_size == entry["bytes"]
        manifest_names.add(path.name)
    assert manifest_names == set(audit.OUTPUTS) - {"sha256_manifest.json"}
    assert len(manifest["frozen_inputs"]) == 14
    assert len(manifest["control_cifs"]) == 60
    assert len(manifest["frozen_alt_cifs"]) == 2179
    assert len(manifest["work_artifacts"]) == 1
    assert {entry["path_scope"] for entry in manifest["control_cifs"]} == {
        "absolute_external"
    }
    assert {entry["path_scope"] for entry in manifest["frozen_alt_cifs"]} == {
        "absolute_external"
    }
    for entry in manifest["control_cifs"] + manifest["frozen_alt_cifs"]:
        assert entry["expected_sha256_match"] is True
        assert entry["bytes"] > 0
        assert len(entry["sha256"]) == 64


def test_committed_control_link_table_provenance_and_frozen_decisions():
    links = _tsv(E / "control_link_table.tsv")
    assert len(links) == 31
    assert list(links[0]) == audit.CONTROL_LINK_FIELDS
    assert len({row["pair_id"] for row in links}) == 31
    panel_counts = {}
    for row in links:
        panel_counts[row["panel_id"]] = panel_counts.get(row["panel_id"], 0) + 1
        source_path = ROOT / row["source_file"]
        assert _sha256(source_path) == row["source_file_sha256"]
        assert _sha256(ROOT / row["source_pre_registration"]) == row[
            "source_pre_registration_sha256"
        ]
        source_rows = _tsv(source_path)
        source_row = next(r for r in source_rows if r.get("pair_id") == row["pair_id"])
        assert audit.sha256_row_default(source_row) == row["source_row_sha256"]
        assert row["candidate_count"]
    assert panel_counts == {
        "stage2_5_old13": 13,
        "stage2_5_1_new9": 9,
        "stage2_5_2_fresh9": 9,
    }
    gate = [row["gate_pass"] for row in links]
    assert gate.count("true") == 27
    assert gate.count("false") == 4
    failures = sorted(
        row["pair_id"] for row in links if row["gate_pass"] == "false"
    )
    assert failures == ["N_10", "N_15", "P_02", "P_03"]
    # Every frozen source commit and panel id is retained unchanged.
    by_panel = {row["panel_id"]: row for row in links}
    for panel in ("old13", "new9", "fresh9"):
        assert by_panel[audit.PANEL_IDS[panel]]["source_commit"] == audit.SOURCE_COMMITS[
            panel
        ]


def test_committed_multisite_decisions_n15_and_p02_sensitivity():
    summary = _json(SUMMARY)
    assert summary["schema_id"] == "stage253_pocket_audit_summary_v1"
    assert summary["status"] == "READY_FOR_CENTRAL_REVIEW"
    assert summary["not_independent_validation"] is True
    assert summary["exploratory_post_hoc_audit"] is True
    assert summary["official_control_results_preserved"] is True
    assert summary["pair_count"] == 31
    assert summary["frozen_official_failures_preserved"] == [
        "N_10",
        "N_15",
        "P_02",
        "P_03",
    ]
    assert summary["file_counts"] == {
        "candidate_rows": 75,
        "decision_rows": 31,
        "inventory_rows": 181,
        "link_rows": 31,
    }
    assert summary["decision_change_count"] == 4
    assert {row["pair_id"] for row in summary["decision_changes"]} == {
        "N_15",
        "P_15",
        "P_09",
        "P_02",
    }
    assert summary["site_rule_status_counts"] == {
        "NO_TARGET_LIGAND_NA": 6,
        "OK_MULTI_POSITION_STABLE": 7,
        "OK_UNIQUE_POSITION": 15,
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION": 3,
    }
    assert summary["non_sealing_guard"]["stage253_w2_evidence_only"] is True
    assert summary["non_sealing_guard"]["locked_v1_exists"] is False

    n15 = summary["n15_independent_site_reproduction"]
    assert len(n15) == 2
    by_residue = {row["reference_site_auth_seq_id"]: row for row in n15}
    assert by_residue["2001"]["primary_pocket_overlap"] == "0.514706"
    assert by_residue["2001"]["primary_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert by_residue["2002"]["primary_pocket_overlap"] == "0.000000"
    assert by_residue["2002"]["primary_call"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    for row in n15:
        assert row["query_contact_count"] == 16
        assert row["reference_contact_count"] == 15
        assert row["n_resolved_ca_pairs"] == 582
        assert row["ca_rmsd_angstrom"] == "0.289000"
        assert row["domain_structurally_supported"] is True

    p02 = summary["p02_role_alternative"]
    assert p02["primary_reference_ccd"] == "NAP"
    assert p02["role_alternative_reference_ccd"] == "FOL"
    for row in p02["base_pair_candidates"]:
        assert row["primary_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
        assert float(row["primary_pocket_overlap"]) < 0.30
    for row in p02["role_alternative_candidates"]:
        assert row["site_scope"] == "role_alternative"
        assert row["primary_call"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        assert row["primary_pocket_overlap"] == "0.872928"
        assert row["reference_site_auth_seq_id"] == "161"
    assert "never replaces" in p02["note"]

    decisions = _tsv(E / "ligand_position_decision_changes.tsv")
    candidates = _tsv(E / "position_candidate_calls.tsv")
    assert len(decisions) == 31
    assert len(candidates) == 75
    assert all(row["selection_reason"] for row in decisions)
    assert all(row["selection_reason"] for row in candidates)
    assert {row["site_scope"] for row in candidates} == {
        "primary_selection",
        "role_alternative",
    }
    for row in candidates:
        if row["site_scope"] == "role_alternative":
            assert row["selection_reason"] == "role_alternative_sensitivity_only"
            assert row["selected_for_primary"] == "0"
        elif row["selected_for_primary"] == "1":
            assert row["selection_reason"].startswith(
                "selected_by_pre_registered_primary_site_rule"
            )
        else:
            assert row["selection_reason"].startswith(
                "primary_site_rule_candidate_not_selected"
            )
    n15_decision = next(row for row in decisions if row["pair_id"] == "N_15")
    assert n15_decision["current_site_rule_status"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    assert n15_decision["current_site_rule_call"] == "UNRESOLVED_DATA"
    assert n15_decision["decision_change"] == "true"
    assert n15_decision["gate_pass"] == "false"
    p02_decision = next(row for row in decisions if row["pair_id"] == "P_02")
    assert p02_decision["observed_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    assert p02_decision["current_site_rule_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    assert p02_decision["p02_role_alternative_calls"] == (
        "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    )
    assert p02_decision["gate_pass"] == "false"


def test_committed_cache_and_path_regression_evidence():
    cache_audit = _json(E / "alt_mapping_cache_audit.json")
    assert cache_audit["exploratory_post_hoc_audit"] is True
    assert cache_audit["schema_id"] == "stage253_alt_mapping_cache_audit_v1"
    assert cache_audit["new_cache"]["status"] == "REUSED_VALID_CACHE"
    assert cache_audit["new_cache"]["final_validation"]["valid"] is True
    assert cache_audit["new_cache"]["counters"]["cache_hit"] == 1
    assert cache_audit["new_cache"]["final_validation"]["validated_pdbs"] == 2179
    assert cache_audit["new_cache"]["final_validation"]["validated_pairs"] == 3529
    assert cache_audit["full_alt_row_scope"] == {
        "input_diagnostics": {
            "expected_hash_mismatch_count": 0,
            "missing_alt_cif_count": 0,
            "n_alt_rows": 7233,
            "n_reference_alt_pairs": 3529,
            "n_unique_pdbs": 2179,
            "reference_hash_mismatch_count": 0,
            "row_expected_hash_mismatch_count": 0,
        },
        "n_alt_rows": 7233,
        "n_reference_alt_pairs": 3529,
        "n_unique_pdbs": 2179,
    }
    assert cache_audit["frozen_alt_row_verification"] == {
        "checked_rows": 7233,
        "mismatch_count": 0,
        "result": {"checked_rows": 7233, "mismatch_count": 0, "mismatches": []},
    }
    comparison = cache_audit["old_cache"]["comparison"]
    assert comparison["mismatch_count"] == 0
    assert comparison["mismatches"] == []
    assert comparison["overlap_pair_comparisons"] == 1944
    assert comparison["old_n_unique_pdbs"] == 1588
    assert comparison["old_n_reference_alt_pairs"] == 1944
    assert cache_audit["old_cache"]["schema_id"] == "stage252_alt_mapping_audit_v1"
    assert cache_audit["old_cache"]["known_validation_weakness"]

    cache_tests = _json(E / "cache_integrity_tests.json")
    assert cache_tests["schema_id"] == "stage253_cache_integrity_tests_v1"
    assert cache_tests["test_count"] == 12
    assert cache_tests["passed_count"] == 12
    assert cache_tests["failed_count"] == 0
    assert cache_tests["all_passed"] is True
    test_names = {row["name"] for row in cache_tests["tests"]}
    assert "valid_payload_accepted" in test_names
    assert "same_pdb_id_changed_cif_hash_rejected" in test_names
    assert "changed_mapping_rule_or_module_hash_rejected" in test_names
    assert "partial_interrupted_complete_false_rejected" in test_names

    path_log = _json(E / "path_regression_log.json")
    assert path_log["status"] == "PASS"
    bug = path_log["old_bug_reproduction"]
    assert bug["raised"] is True
    assert bug["exception_type"] == "ValueError"
    assert bug["line"] == 2048
    assert bug["function"] == "build_manifest"
    assert "relative_to(ROOT)" in bug["source_line"]
    assert bug["traceback_tail"]
    equivalence = path_log["internal_external_equivalence"]
    assert equivalence["internal_exit_code"] == 0
    assert equivalence["external_exit_code"] == 0
    assert equivalence["same_output_filenames"] is True
    assert equivalence["decision_tables_byte_identical"] is True
    for name in audit.DECISION_TABLES:
        assert equivalence["decision_tables"][name]["byte_identical"] is True
        assert (
            equivalence["decision_tables"][name]["internal_sha256"]
            == equivalence["decision_tables"][name]["external_sha256"]
        )
        assert equivalence["decision_tables"][name]["internal_sha256"] == _sha256(
            E / name
        )
    assert equivalence["internal_manifest_verification"]["ok"] is True
    assert equivalence["external_manifest_verification"]["ok"] is True
    assert equivalence["internal_manifest_verification"]["mismatch_count"] == 0
    assert equivalence["external_manifest_verification"]["missing_count"] == 0
    assert path_log["manifest_verification"]["verification_phase"] == (
        "provisional_before_external_child"
    )
    assert path_log["manifest_verification"]["ok"] is True


def test_committed_duplicate_report_report_text_and_optional_final_receipt():
    duplicate = _json(E / "duplicate_position_report.json")
    assert duplicate["n_inventory_instances"] == 181
    assert duplicate["n_duplicate_groups"] == 0
    assert duplicate["counts"]["spatial_duplicate_groups"] == 0
    assert duplicate["counts"]["pair_reuse_pdbs"] == 2
    assert duplicate["counts"]["pair_reuse_residue_instances"] == 2
    assert len(duplicate["pair_reuse_pdbs"]) == 2

    report = (E / "REPORT.ko.md").read_text(encoding="utf-8")
    for needle in (
        "READY_FOR_CENTRAL_REVIEW",
        "탐색적 사후 감사",
        "독립 검증은 별도 사전등록",
        "181개 전체 리간드 인스턴스",
        "selection_reason",
        "N_15 독립 재현",
        "0.514706",
        "contacts query/ref=16/15",
        "resolved CA=582",
        "RMSD=0.289000",
        "P_02 NAP/FOL 역할 분리",
        "## 3. 31개 대조군 쌍 전체 요약",
        "## 4. 후보별 위치·접촉·선택 사유 상세",
        "| N_15 |",
        "selected_by_pre_registered_primary_site_rule",
        "E. coli DHFR",
        "PARTIAL_DOMAIN_POCKET_OVERLAP",
        "0.872928",
        "manifest_verification_final.json",
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "중앙 승인 증적이 아닙니다",
    ):
        assert needle in report

    receipt_path = audit.WORK_ROOT_DEFAULT / "manifest_verification_final.json"
    if not receipt_path.exists():
        pytest.skip("local work-dir final manifest receipt not present")
    receipt = _json(receipt_path)
    assert receipt["sha256_manifest_sha256"] == _sha256(MANIFEST)
    assert receipt["verification"]["ok"] is True
    assert receipt["verification"]["mismatch_count"] == 0
    assert receipt["verification"]["missing_count"] == 0
    assert receipt["verification"]["extra_count"] == 0


def test_primary_conformer_occupancy_and_altloc_tie_break():
    tied = [
        _atom("C1", "B", 0.5, (9.0, 0.0, 0.0)),
        _atom("C1", "A", 0.5, (1.0, 0.0, 0.0)),
        _atom("C2", "", 1.0, (0.0, 0.0, 0.0)),
    ]
    chosen = audit.choose_primary_conformer(tied)
    assert chosen["primary_altloc"] == "A"
    assert chosen["occupancy_all_zero"] is False
    assert len(chosen["primary_heavy"]) == 2
    assert set(chosen["primary_heavy"]) == {(0.0, 0.0, 0.0), (1.0, 0.0, 0.0)}
    assert chosen["primary_has_carbon"] is True

    higher_b = [
        _atom("C1", "A", 0.4, (1.0, 0.0, 0.0)),
        _atom("C1", "B", 0.6, (2.0, 0.0, 0.0)),
    ]
    assert audit.choose_primary_conformer(higher_b)["primary_altloc"] == "B"
    assert audit.choose_primary_conformer(higher_b)["primary_heavy"] == ((2.0, 0.0, 0.0),)

    zero_only = [_atom("C1", "A", 0.0, (1.0, 0.0, 0.0))]
    all_zero = audit.choose_primary_conformer(zero_only)
    assert all_zero["occupancy_all_zero"] is True
    assert all_zero["primary_heavy"] == ()
    assert all_zero["primary_altloc"] == ""

    # Zero-occupancy altloc is excluded even when a zero-occupancy B exists.
    filtered = [
        _atom("C1", "A", 0.0, (1.0, 0.0, 0.0)),
        _atom("C1", "B", 0.7, (3.0, 0.0, 0.0)),
    ]
    filtered_result = audit.choose_primary_conformer(filtered)
    assert filtered_result["primary_altloc"] == "B"
    assert filtered_result["primary_heavy"] == ((3.0, 0.0, 0.0),)


def test_spatial_linear_cross_chain_and_pair_reuse_duplicates():
    coords = (
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
    )
    a = _raw_instance(chain="A", seq="100", coords=coords)
    b = _raw_instance(chain="B", seq="200", coords=coords)
    report = audit.annotate_duplicates(
        [a, b], pair_membership={"TEST": {"P_1": ["query"], "P_2": ["reference"]}}
    )
    assert report["counts"]["spatial_duplicate_groups"] == 1
    assert report["counts"]["cross_chain_duplicate_groups"] == 1
    assert report["counts"]["pair_reuse_pdbs"] == 1
    assert report["spatial_duplicate_groups"][0]["flags"] == [
        "SPATIAL_DUPLICATE_GROUP",
        "CROSS_CHAIN_DUPLICATE",
    ]
    assert a.cross_chain_duplicate is True
    assert a.canonical_group_id == b.canonical_group_id
    assert a.pair_reuse_duplicate is True
    assert {"SPATIAL_DUPLICATE_GROUP", "CROSS_CHAIN_DUPLICATE", "PAIR_REUSE_DUPLICATE"} <= set(
        a.duplicate_flags
    )
    sites = audit.build_physical_sites([a, b], "LIG")
    assert len(sites) == 1
    assert len(sites[0].members) == 2

    # Same linear key with two altloc sets is flagged as a linear duplicate.
    x = _raw_instance(pdb_id="TEST2", chain="A", seq="100", altloc_set="A", coords=coords)
    y = _raw_instance(pdb_id="TEST2", chain="A", seq="100", altloc_set="B", coords=coords)
    linear_report = audit.annotate_duplicates([x, y])
    assert linear_report["counts"]["linear_duplicate_groups"] == 1
    assert x.linear_duplicate_count == 2
    assert "SAME_LINEAR_DUPLICATE" in x.duplicate_flags
    assert "SAME_LINEAR_DUPLICATE" in y.duplicate_flags


def test_structural_annotation_matching_and_optional_parse():
    inst = _raw_instance(
        chain="A",
        label_chain="B",
        seq="101",
        label_seq="5",
        altloc_set="A",
    )
    rows = [
        {
            "site_id": "S1",
            "auth_asym_id": "A",
            "label_asym_id": "X",
            "auth_comp_id": "LIG",
            "label_comp_id": "LIG",
            "auth_seq_id": "101",
            "label_seq_id": "99",
            "pdbx_auth_ins_code": "",
            "label_alt_id": "",
            "_site_details": "site one",
        },
        {
            "site_id": "S2",
            "auth_asym_id": "Y",
            "label_asym_id": "B",
            "auth_comp_id": "LIG",
            "label_comp_id": "LIG",
            "auth_seq_id": "999",
            "label_seq_id": "5",
            "pdbx_auth_ins_code": "",
            "label_alt_id": "A",
            "_site_details": "site two",
        },
        {
            "site_id": "S3",
            "auth_asym_id": "A",
            "label_asym_id": "B",
            "auth_comp_id": "LIG",
            "label_comp_id": "LIG",
            "auth_seq_id": "101",
            "label_seq_id": "5",
            "pdbx_auth_ins_code": "",
            "label_alt_id": "B",
            "_site_details": "wrong altloc",
        },
        {
            "site_id": "S4",
            "auth_asym_id": "A",
            "label_asym_id": "B",
            "auth_comp_id": "OTH",
            "label_comp_id": "OTH",
            "auth_seq_id": "101",
            "label_seq_id": "5",
            "pdbx_auth_ins_code": "",
            "label_alt_id": "",
            "_site_details": "wrong ccd",
        },
    ]
    ids, details = audit.match_annotations(inst, rows)
    assert ids == ("S1", "S2")
    assert details == ("site one", "site two")

    cif = audit.CONTROL_CIF_DIRS["fresh9"] / "1B8Y.cif.gz"
    if not cif.exists():
        pytest.skip("local control CIF not present")
    parsed = audit.parse_site_annotations(cif)
    assert parsed["available"] is True
    assert parsed["error"] is None
    assert parsed["rows"]
    assert "site_id" in parsed["rows"][0]


def _write_site_cif(
    path: Path,
    rows: Sequence[Sequence[str]],
    details: Sequence[str],
) -> Path:
    columns = (
        "id",
        "site_id",
        "auth_asym_id",
        "label_asym_id",
        "auth_comp_id",
        "label_comp_id",
        "auth_seq_id",
        "label_seq_id",
        "pdbx_auth_ins_code",
        "label_alt_id",
    )
    lines = ["data_TEST", "loop_", "_struct_site.id", "_struct_site.details"]
    lines.extend(
        f"{row[1]} '{details[index]}'" for index, row in enumerate(rows)
    )
    lines.extend(["loop_"])
    lines.extend(f"_struct_site_gen.{column}" for column in columns)
    lines.extend(" ".join(row) for row in rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_order_invariance_atoms_ligands_chains_and_cif_rows(tmp_path):
    pytest.importorskip("gemmi")
    atoms = [
        _atom("C1", "A", 0.5, (0.0, 0.0, 0.0)),
        _atom("C2", "A", 0.7, (1.0, 0.0, 0.0)),
        _atom("C3", "B", 0.5, (3.0, 0.0, 0.0)),
        _atom("C4", "B", 0.5, (4.0, 0.0, 0.0)),
    ]
    conformer_outputs = [
        audit.choose_primary_conformer(list(order))
        for order in permutations(atoms)
    ]
    assert all(output == conformer_outputs[0] for output in conformer_outputs)
    assert conformer_outputs[0]["primary_altloc"] == "A"
    assert conformer_outputs[0]["primary_heavy"] == (
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
    )

    coords = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0))
    first = _raw_instance(
        pdb_id="ORD", chain="A", seq="10", coords=coords,
        annotation_site_ids=("ANN_A",),
    )
    second = _raw_instance(
        pdb_id="ORD", chain="B", seq="20", coords=coords,
        annotation_site_ids=("ANN_B",),
    )
    third = _raw_instance(
        pdb_id="ORD", chain="C", seq="30",
        coords=((10.0, 0.0, 0.0), (11.0, 0.0, 0.0)),
        annotation_site_ids=(),
    )
    reports = []
    sites_by_order = []
    for order in (permutations((first, second, third))):
        instances = list(order)
        report = audit.annotate_duplicates(instances)
        reports.append(
            (
                report["counts"],
                report["spatial_duplicate_groups"],
                tuple(
                    sorted(
                        (inst.instance_key, inst.canonical_group_id, inst.duplicate_flags)
                        for inst in instances
                    )
                ),
            )
        )
        sites = audit.build_physical_sites(instances, "LIG")
        sites_by_order.append(
            tuple(
                (
                    site.site_id,
                    site.annotation_site_ids,
                    tuple(m.instance_key for m in site.members),
                )
                for site in sites
            )
        )
    assert all(report == reports[0] for report in reports)
    assert all(sites == sites_by_order[0] for sites in sites_by_order)

    # Linear-only duplicates remain collapsed as one physical site but are not
    # mislabeled as spatial duplicates when coordinates do not overlap.
    x = _raw_instance(
        pdb_id="LIN", chain="A", seq="100", altloc_set="A",
        coords=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),
    )
    y = _raw_instance(
        pdb_id="LIN", chain="A", seq="100", altloc_set="B",
        coords=((10.0, 0.0, 0.0), (11.0, 0.0, 0.0)),
    )
    linear_only = audit.annotate_duplicates([y, x])
    assert linear_only["counts"]["linear_duplicate_groups"] == 1
    assert linear_only["counts"]["spatial_duplicate_groups"] == 0
    assert "SPATIAL_DUPLICATE_GROUP" not in x.duplicate_flags
    assert "SPATIAL_DUPLICATE_GROUP" not in y.duplicate_flags
    assert x.canonical_group_id == y.canonical_group_id
    assert len(audit.build_physical_sites([y, x], "LIG")) == 1

    rows = [
        (
            "1", "S1", "A", "A", "LIG", "LIG", "101", "101", "?", "?",
        ),
        (
            "2", "S2", "A", "A", "LIG", "LIG", "101", "101", "?", "?",
        ),
    ]
    details = ["site one", "site two"]
    forward = _write_site_cif(tmp_path / "forward.cif", rows, details)
    reverse = _write_site_cif(
        tmp_path / "reverse.cif",
        list(reversed(rows)),
        list(reversed(details)),
    )
    parsed_forward = audit.parse_site_annotations(forward)
    parsed_reverse = audit.parse_site_annotations(reverse)
    inst = _raw_instance(chain="A", seq="101")
    for parsed in (parsed_forward, parsed_reverse):
        ids, details = audit.match_annotations(inst, parsed["rows"])
        assert ids == ("S1", "S2")
        assert details == ("site one", "site two")
    assert parsed_forward["detail_map"] == parsed_reverse["detail_map"]


def test_site_selection_statuses_and_permutation_invariance():
    no_ann = _site("site_a")
    annotated = _site("site_b", ("ANN1",))
    another_ann = _site("site_c", ("ANN2",))

    def resolve(sites, **kwargs):
        kwargs.setdefault("n_self_mapping_chains", 1)
        return audit.resolve_side_site_selection(
            target_ccd="LIG", sites=sites, **kwargs
        )

    assert resolve([])["status"] == "UNKNOWN_NO_TARGET_LIGAND_POSITION"
    assert resolve([], n_target_instances=2, target_all_zero=True)["status"] == (
        "UNKNOWN_ALL_ZERO_OCCUPANCY"
    )
    assert resolve([no_ann], n_self_mapping_chains=0)["status"] == (
        "UNKNOWN_NO_POLYMER_CHAIN_SELF_MAP"
    )
    assert resolve([no_ann], cif_status="MISSING")["status"] == (
        "UNKNOWN_MISSING_COORDINATES"
    )
    assert resolve([no_ann], cif_status="PARSE_ERROR")["status"] == (
        "UNKNOWN_PARSE_FAILURE"
    )
    assert audit.resolve_side_site_selection(target_ccd=None, sites=[])["status"] == (
        "NO_TARGET_LIGAND_NA"
    )
    assert resolve([no_ann])["status"] == "OK_UNIQUE_POSITION"
    single = resolve([no_ann])
    assert single["selected_site_ids"] == ["site_a"]

    annotated_unique = resolve([no_ann, annotated])
    assert annotated_unique["status"] == "OK_ANNOTATED_UNIQUE"
    assert annotated_unique["selected_site_ids"] == ["site_b"]
    assert annotated_unique["annotated_site_ids"] == ["site_b"]
    assert annotated_unique["pending_consensus"] is False

    pending_no_ann = resolve([_site("z"), no_ann, _site("a")])
    assert pending_no_ann["status"] == "MULTI_POSITION_PENDING"
    assert pending_no_ann["pending_consensus"] is True
    pending_multi_ann = resolve([annotated, no_ann, another_ann])
    assert pending_multi_ann["status"] == "MULTI_POSITION_PENDING"
    assert pending_multi_ann["pending_consensus"] is True
    assert pending_multi_ann["annotated_site_ids"] == ["site_b", "site_c"]

    cases = [
        ([no_ann], {}),
        ([no_ann, annotated], {}),
        ([_site("z"), no_ann, _site("a")], {}),
        ([annotated, no_ann, another_ann], {}),
        ([], {"n_target_instances": 2, "target_all_zero": True}),
    ]
    for sites, kwargs in cases:
        outputs = []
        for perm in permutations(sites):
            result = resolve(list(perm), **kwargs)
            outputs.append(
                (
                    result["status"],
                    tuple(result["selected_site_ids"]),
                    tuple(result["site_ids_to_evaluate"]),
                    tuple(result["annotated_site_ids"]),
                )
            )
        assert len(set(outputs)) == 1


def test_chain_pairing_tie_ambiguity_detection(monkeypatch):
    chain_a = SimpleNamespace(auth="A", label="A")
    chain_b = SimpleNamespace(auth="B", label="B")
    ligand = SimpleNamespace(heavy_count=20)
    q_chains = [
        {"chain": chain_a, "ligand": ligand, "contact_count": 3},
        {"chain": chain_b, "ligand": ligand, "contact_count": 3},
    ]
    r_chains = [
        {"chain": chain_a, "ligand": ligand, "contact_count": 3},
    ]

    def fake_eval(*args, **kwargs):
        q_auth = kwargs["q_chain_entry"]["chain"].auth
        return {
            "primary_call": (
                "SUPPORTED_DOMAIN_POCKET_OVERLAP"
                if q_auth == "A"
                else "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
            ),
            "chain_pairing_ambiguous": False,
        }

    monkeypatch.setattr(audit, "_eval_selected_combo", fake_eval)
    result = audit._select_best_chain_pair(
        None,
        q_chains=q_chains,
        r_chains=r_chains,
        q_site=None,
        r_site=None,
        base={},
        original_row=None,
        extended_row=None,
        n_q_eligible=1,
        n_r_eligible=1,
        site_scope="primary_selection",
        selected_for_primary=True,
        q_conformer="",
        r_conformer="",
    )
    assert result["chain_pairing_ambiguous"] is True
    assert result["primary_call"] == "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS"
    assert result["unresolved_reason"] == "tied_best_chain_pairings_yield_different_calls"
    assert len(result["chain_pairing_candidates"]) == 2
    assert all(row["best_ranked"] for row in result["chain_pairing_candidates"])

    no_contact = audit._select_best_chain_pair(
        None,
        q_chains=[{"chain": chain_a, "ligand": ligand, "contact_count": 0}],
        r_chains=r_chains,
        q_site=None,
        r_site=None,
        base={},
        original_row=None,
        extended_row=None,
        n_q_eligible=1,
        n_r_eligible=1,
        site_scope="primary_selection",
        selected_for_primary=True,
        q_conformer="",
        r_conformer="",
    )
    assert no_contact["primary_call"] == "UNRESOLVED_DATA"
    assert no_contact["chain_pairing_ambiguous"] is True


def test_invalid_cache_payload_rejections():
    rules, inputs, results, payload = _cache_payload()
    valid = audit.validate_cache_payload(
        payload,
        expected_rules=rules,
        expected_inputs=inputs,
        expected_n_alt_rows=1,
    )
    assert valid["valid"] is True
    assert valid["reasons"] == []
    assert valid["validated_pdbs"] == 1
    assert valid["validated_pairs"] == 1

    changed_cif_inputs = copy.deepcopy(inputs)
    changed_cif_inputs["cif_actual_sha256_by_pdb_id"]["1ABC"] = "c" * 64
    result = audit.validate_cache_payload(
        payload, expected_rules=rules, expected_inputs=changed_cif_inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "inputs_mismatch" in result["reasons"]
    assert "cache_key_mismatch" in result["reasons"]

    ref_hash = inputs["sorted_alt_pair_keys"][0][1]
    changed_ref_inputs = copy.deepcopy(inputs)
    changed_ref_inputs["reference_sequence_sha256_by_reference_hash"][ref_hash] = "d" * 64
    result = audit.validate_cache_payload(
        payload, expected_rules=rules, expected_inputs=changed_ref_inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "inputs_mismatch" in result["reasons"]

    changed_rules = copy.deepcopy(rules)
    changed_rules["coverage_min"] = 0.51
    result = audit.validate_cache_payload(
        payload, expected_rules=changed_rules, expected_inputs=inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "rules_mismatch" in result["reasons"]

    version_payload = copy.deepcopy(payload)
    version_payload["mapping_rules_version"] = "stage253_alt_mapping_rules_v2"
    result = audit.validate_cache_payload(
        version_payload, expected_rules=rules, expected_inputs=inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "mapping_rules_version_mismatch" in result["reasons"]

    schema_payload = copy.deepcopy(payload)
    schema_payload["schema_id"] = "stage252_alt_mapping_audit_v1"
    result = audit.validate_cache_payload(
        schema_payload, expected_rules=rules, expected_inputs=inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "schema_mismatch" in result["reasons"]

    tampered = copy.deepcopy(payload)
    tampered["results_by_pdb"]["1ABC"]["reference_sequences"][ref_hash][
        "strict_matching_chain_auth_ids"
    ] = ["B"]
    result = audit.validate_cache_payload(
        tampered, expected_rules=rules, expected_inputs=inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "result_digest_mismatch" in result["reasons"]

    partial = copy.deepcopy(payload)
    partial["complete"] = False
    result = audit.validate_cache_payload(
        partial, expected_rules=rules, expected_inputs=inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "complete_not_true" in result["reasons"]

    missing = copy.deepcopy(payload)
    del missing["result_digest"]
    result = audit.validate_cache_payload(
        missing, expected_rules=rules, expected_inputs=inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "required_fields_missing" in result["reasons"]

    extra = copy.deepcopy(payload)
    extra["results_by_pdb"]["2XYZ"] = copy.deepcopy(results["1ABC"])
    result = audit.validate_cache_payload(
        extra, expected_rules=rules, expected_inputs=inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "results_extra_pdbs" in result["reasons"]

    parse_payload = copy.deepcopy(payload)
    parse_payload["results_by_pdb"]["1ABC"]["parse_error"] = "broken_cif"
    parse_payload["parse_failures"] = [{"pdb_id": "1ABC", "parse_error": "broken_cif"}]
    parse_payload["result_digest"] = audit.compute_cache_digests(
        rules, inputs, parse_payload["results_by_pdb"]
    )["result_digest"]
    result = audit.validate_cache_payload(
        parse_payload, expected_rules=rules, expected_inputs=inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "parse_failures_present" in result["reasons"]

    old_payload = {
        "schema_id": "stage252_alt_mapping_audit_v1",
        "results_by_pdb": results,
        "unique_pdbs": 1,
    }
    result = audit.validate_cache_payload(
        old_payload, expected_rules=rules, expected_inputs=inputs, expected_n_alt_rows=1
    )
    assert result["valid"] is False
    assert "schema_mismatch" in result["reasons"]
    assert "required_fields_missing" in result["reasons"]

    assert results == payload["results_by_pdb"]


def test_atomic_cache_reuse_recompute_and_partial_ignore(tmp_path, monkeypatch):
    rules, inputs, _, _ = _cache_payload()
    ref_hash = inputs["sorted_alt_pair_keys"][0][1]
    cache_inputs = {
        "rules": rules,
        "inputs": inputs,
        "diagnostics": {"n_alt_rows": 1},
        "pdb_to_refs": {"1ABC": [ref_hash]},
        "target_sequences": {ref_hash: "MAAAA"},
    }

    def fake_worker(task):
        pdb_id, cif_path, expected_sha, seq_map = task
        return {
            "alt_pdb_id": pdb_id,
            "cif_path": cif_path,
            "expected_sha256": expected_sha,
            "actual_sha256": expected_sha,
            "sha_ok": True,
            "parse_error": None,
            "reference_sequences": {
                key: {
                    "strict_matching_chain_auth_ids": ["A"],
                    "tolerant_matching_chain_auth_ids": ["A"],
                }
                for key in seq_map
            },
        }

    monkeypatch.setattr(audit, "_alt_cache_worker", fake_worker)
    monkeypatch.setattr(audit, "ALT_CIF_DIR", tmp_path / "alt_cif")
    cache_path = tmp_path / "cache" / "alt_mapping_audit_v2.json"

    first = audit.compute_alt_cache(cache_inputs, cache_path, max_workers=1)
    assert first["status"] == "BUILT_MISSING_CACHE"
    assert first["build_performed"] is True
    assert first["counters"] == {
        "cache_hit": 0,
        "cache_miss": 1,
        "cache_invalid": 0,
        "recomputations": 1,
    }
    assert cache_path.is_file()
    assert list(cache_path.parent.glob("*.partial")) == []

    reused = audit.compute_alt_cache(cache_inputs, cache_path, max_workers=1)
    assert reused["status"] == "REUSED_VALID_CACHE"
    assert reused["build_performed"] is False
    assert reused["counters"]["cache_hit"] == 1
    assert reused["ignored_partial_files"] == []

    partial_path = cache_path.with_name(cache_path.name + ".interrupted.partial")
    partial_path.write_text("not a complete cache\n", encoding="utf-8")
    reused_with_partial = audit.compute_alt_cache(cache_inputs, cache_path, max_workers=1)
    assert reused_with_partial["status"] == "REUSED_VALID_CACHE"
    assert reused_with_partial["ignored_partial_files"] == [partial_path.name]
    partial_path.unlink()

    cache_path.write_text("{broken json", encoding="utf-8")
    rebuilt = audit.compute_alt_cache(cache_inputs, cache_path, max_workers=1)
    assert rebuilt["status"] == "BUILT_INVALID_CACHE"
    assert rebuilt["build_performed"] is True
    assert rebuilt["initial_validation"]["valid"] is False
    assert any(
        reason.startswith("unreadable_or_malformed")
        for reason in rebuilt["initial_validation"]["reasons"]
    )
    assert _json(cache_path)["complete"] is True

    changed_rules = copy.deepcopy(rules)
    changed_rules["coverage_min"] = 0.51
    changed_inputs = copy.deepcopy(cache_inputs)
    changed_inputs["rules"] = changed_rules
    rebuilt_rule = audit.compute_alt_cache(changed_inputs, cache_path, max_workers=1)
    assert rebuilt_rule["status"] == "BUILT_INVALID_CACHE"
    assert "rules_mismatch" in rebuilt_rule["initial_validation"]["reasons"]
    assert rebuilt_rule["build_performed"] is True
    assert _json(cache_path)["rules"]["coverage_min"] == 0.51


def test_manifest_tamper_missing_extra_and_path_scope(tmp_path):
    evidence = tmp_path / "external_evidence"
    evidence.mkdir()
    report = evidence / "report.md"
    report.write_text("first version\n", encoding="utf-8")
    entry = audit._manifest_entry(report, "committed_evidence_output")
    assert entry["path_scope"] == "absolute_external"
    assert entry["path"] == str(report.resolve())
    assert entry["sha256"] == _sha256(report)
    assert entry["bytes"] == report.stat().st_size
    manifest = {
        "files": [entry],
        "frozen_inputs": [],
        "control_cifs": [],
        "frozen_alt_cifs": [],
        "work_artifacts": [],
    }
    verified = audit.verify_evidence_manifest(evidence, manifest)
    assert verified["ok"] is True
    assert verified["mismatch_count"] == 0
    assert verified["missing_count"] == 0
    assert verified["extra_count"] == 0

    internal_entry = audit._manifest_entry(
        E / "pocket_audit_summary.json", "committed_evidence_output"
    )
    assert internal_entry["path_scope"] == "repo_relative"
    assert not Path(internal_entry["path"]).is_absolute()
    assert audit._resolve_manifest_path(internal_entry) == (
        E / "pocket_audit_summary.json"
    ).resolve()

    report.write_text("tampered version\n", encoding="utf-8")
    tampered = audit.verify_evidence_manifest(evidence, manifest)
    assert tampered["ok"] is False
    assert tampered["mismatch_count"] == 1

    report.unlink()
    missing = audit.verify_evidence_manifest(evidence, manifest)
    assert missing["ok"] is False
    assert missing["missing_count"] == 1

    report.write_text("first version\n", encoding="utf-8")
    (evidence / "unexpected.txt").write_text("extra\n", encoding="utf-8")
    extra = audit.verify_evidence_manifest(evidence, manifest)
    assert extra["ok"] is False
    assert extra["extra_count"] == 1
    assert extra["extra"] == [str((evidence / "unexpected.txt").resolve())]


def test_old_external_path_bug_reproduced(tmp_path):
    result = audit.reproduce_old_external_path_bug(tmp_path)
    assert result["raised"] is True
    assert result["exception_type"] == "ValueError"
    assert result["function"] == "build_manifest"
    assert result["line"] == 2048
    assert "relative_to(ROOT)" in result["source_line"]
    assert any(
        Path(frame["file"]).name == "step11_stage2_5_2_w2_pocket_audit.py"
        for frame in result["traceback_tail"]
    )
    assert not (Path(result["external_path"])).exists()
