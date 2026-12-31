"""Portable tests for Stage 2.5 W2 independent structural/pocket audit.

The synthetic tests exercise frozen mathematical/eligibility rules without
reading private molecular caches or invoking MMseqs2.  Committed evidence
invariants are checked directly; optional local provenance replay skips when
the private input cache is absent.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / "benchmarks/docking_search_v2"
sys.path.insert(0, str(B))
try:
    import step11_stage2_5_w2_pocket_audit as audit
finally:
    sys.path.pop(0)

E = audit.EVIDENCE_DIR
PRE = E / "pre_registration.json"
AMENDMENT = E / "pre_registration_amendment_1.json"
SUMMARY = E / "pocket_audit_summary.json"


def _residue(
    aa: str,
    *,
    ca: np.ndarray | None = None,
    heavy: np.ndarray | None = None,
    index: int = 0,
) -> audit.PolymerResidue:
    return audit.PolymerResidue(
        auth_seqid=str(index + 1),
        seqid_num=index + 1,
        resname="ALA",
        aa=aa,
        ca=np.array([0.0, 0.0, 0.0]) if ca is None else np.asarray(ca, dtype=float),
        heavy=np.empty((0, 3), dtype=float)
        if heavy is None
        else np.asarray(heavy, dtype=float),
    )


def _chain(sequence: str, heavy: np.ndarray | None = None) -> audit.PolymerChain:
    residues = []
    for index, aa in enumerate(sequence):
        h = None
        if heavy is not None and index < len(heavy):
            h = np.asarray(heavy[index], dtype=float).reshape(-1, 3)
        residues.append(_residue(aa, heavy=h, index=index))
    return audit.PolymerChain(auth="A", label="A", residues=residues)


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tsv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def test_pre_registration_manifests_are_locked():
    assert _sha256(PRE) == audit.EXPECTED_PRE_REG_SHA
    assert _sha256(AMENDMENT) == audit.EXPECTED_AMENDMENT_SHA
    assert _sha256(audit.PROTOCOL_PATH) == audit.EXPECTED_PROTOCOL_SHA
    pre = _json(PRE)
    amendment = _json(AMENDMENT)
    assert pre["frozen_scope"]["expected_review_rows"] == 97
    assert pre["frozen_scope"]["expected_domain_hit_rows"] == 312
    assert pre["frozen_scope"]["expected_unique_query_hashes"] == 65
    assert pre["frozen_scope"]["expected_unique_reference_sequences"] == 266
    assert pre["frozen_scope"]["expected_reference_target_universe"] == 4775
    assert (
        pre["frozen_scope"]["expected_review_primary_clusters_affected"] == 53
    )
    assert (
        pre["frozen_scope"][
            "expected_review_primary_clusters_losing_all_members"
        ]
        == 49
    )
    assert amendment["original_pre_registration_sha256"] == audit.EXPECTED_PRE_REG_SHA
    assert amendment["status_before_any_borderline_structural_or_pocket_metrics"]
    assert "candidate_side_chain" in amendment.get("reason", "") or (
        "candidate" in amendment.get("reason", "").lower()
    )


def test_verify_pre_registration_and_guard_when_local_cache_present(monkeypatch, tmp_path):
    from tests.unit._vault_test_fixtures import (
        make_isolated_pre_sealing_vault,
        patch_hardcoded_locked_v1_path,
    )

    if not PRE.exists():
        pytest.skip("committed pre-registration not present in checkout")
    pre = _json(PRE)
    missing = [
        record["path"]
        for record in pre.get("input_provenance", {}).values()
        if not Path(record["path"]).exists()
    ]
    if missing:
        pytest.skip("private Stage 2.2 pre-registration input cache unavailable")
    assert audit.verify_pre_registration() == pre
    iso_vault = make_isolated_pre_sealing_vault(tmp_path)
    patch_hardcoded_locked_v1_path(monkeypatch, audit, iso_vault / "locked_v1")
    guard = audit.non_sealing_guard()
    assert guard["vault_sealed"] is False
    assert guard["STAGE2_TRAINING_AUTHORIZED"] is False
    assert guard["G4_STATUS"] == "BLOCKED"
    assert guard["G6_STATUS"] == "BLOCKED"
    assert guard["locked_v1_exists"] is False
    assert all(not value for value in guard["claim_flags"].values())


def test_global_mapping_requires_zero_non_x_mismatches_and_coverage():
    rng = np.random.default_rng(20261227)
    alphabet = np.array(list("ACDEFGHIKLMNPQRSTVWY"))
    full = "".join(rng.choice(alphabet, size=120))
    exact = _chain(full[20:80])
    mapping = audit.map_chain_to_full(exact, full)
    assert mapping is not None
    assert mapping.mapped_count == 60
    assert mapping.coverage == pytest.approx(0.5)
    assert mapping.identity_non_x == 1.0
    # One non-X mismatch in the aligned segment must fail closed.
    mutated_seq = list(full[20:80])
    mutated_seq[10] = "W" if mutated_seq[10] != "W" else "A"
    assert audit.map_chain_to_full(_chain("".join(mutated_seq)), full) is None
    # Less than 50% aligned coverage must fail closed.
    assert audit.map_chain_to_full(_chain(full[20:79]), full) is None
    # X ambiguity in the observed chain is ignored, but still counts aligned.
    x_seq = list(full[20:80])
    x_seq[10] = "X"
    mapping_x = audit.map_chain_to_full(_chain("".join(x_seq)), full)
    assert mapping_x is not None
    assert mapping_x.identity_non_x == 1.0
    assert mapping_x.mapped_count == 60


def test_kabsch_is_proper_rotation_and_domain_thresholds():
    rng = np.random.default_rng(20261227)
    points = rng.normal(size=(60, 3))
    angle = 0.7
    rotation = np.array(
        [
            [np.cos(angle), -np.sin(angle), 0.0],
            [np.sin(angle), np.cos(angle), 0.0],
            [0.0, 0.0, 1.0],
        ]
    )
    shift = np.array([12.0, -4.0, 7.5])
    reference = points @ rotation + shift
    fit = audit.kabsch(points, reference)
    assert fit["rmsd"] == pytest.approx(0.0, abs=1e-10)
    assert np.linalg.det(fit["rotation"]) == pytest.approx(1.0, abs=1e-10)
    assert np.allclose(fit["aligned"], reference, atol=1e-10)
    # Kabsch must not use reflection.
    reflected = points.copy()
    reflected[:, 0] *= -1.0
    flip = audit.kabsch(points, reflected)
    assert fit["rmsd"] < 1e-6
    assert np.linalg.det(flip["rotation"]) == pytest.approx(1.0, abs=1e-10)

    q_chain = audit.PolymerChain(
        auth="Q",
        label="Q",
        residues=[
            _residue("A", ca=points[i], index=i) for i in range(60)
        ],
    )
    r_chain = audit.PolymerChain(
        auth="R",
        label="R",
        residues=[
            _residue("A", ca=reference[i], index=i) for i in range(60)
        ],
    )
    pairs = [(i, i) for i in range(60)]
    ok = audit.evaluate_domain_metrics(pairs, q_chain, r_chain, 60)
    assert ok["domain_structurally_supported"] is True
    assert ok["n_resolved_ca_pairs"] == 60
    assert ok["ca_rmsd_angstrom"] == pytest.approx(0.0, abs=1e-10)
    assert ok["fraction_of_resolved_ca_pairs_within_5A"] == 1.0
    # Alignment fraction below 0.50 is unsupported.
    low_fraction = audit.evaluate_domain_metrics(pairs, q_chain, r_chain, 121)
    assert low_fraction["domain_structurally_supported"] is False
    # Fewer than 40 resolved CA pairs is unsupported.
    too_short = audit.evaluate_domain_metrics(
        pairs[:39], q_chain, r_chain, 39
    )
    assert too_short["domain_structurally_supported"] is False


def test_parse_alignment_strings_maps_full_positions_and_checks_endpoints():
    qaln = "AC-DE"
    taln = "A-CD-"
    pairs = audit.parse_alignment_strings(qaln, taln, 1, 4, 2, 4)
    assert pairs == [(0, 1), (2, 3)]
    with pytest.raises(ValueError, match="endpoint mismatch"):
        audit.parse_alignment_strings(qaln, taln, 1, 5, 2, 4)
    with pytest.raises(ValueError, match="lengths differ"):
        audit.parse_alignment_strings("AC", "A", 1, 2, 1, 1)


def test_contact_metrics_classification_and_pocket_overlap_boundaries():
    metrics = audit.evaluate_contact_metrics(
        [(0, 0), (1, 1), (2, 2)], {0, 1, 2}, {1, 2, 3}
    )
    assert metrics["n_aligned_pair_both_contact"] == 2
    assert metrics["contact_pair_recall_query"] == pytest.approx(2 / 3)
    assert metrics["contact_pair_recall_reference"] == pytest.approx(2 / 3)
    assert metrics["contact_jaccard_aligned"] == pytest.approx(2 / 4)
    assert audit.classify_hit(True, 0.50, query_contacts=1) == (
        "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    )
    assert audit.classify_hit(True, 0.499999, query_contacts=1) == (
        "PARTIAL_DOMAIN_POCKET_OVERLAP"
    )
    assert audit.classify_hit(True, 0.20, query_contacts=1) == (
        "PARTIAL_DOMAIN_POCKET_OVERLAP"
    )
    assert audit.classify_hit(True, 0.199999, query_contacts=1) == (
        "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    )
    assert audit.classify_hit(False, 0.80, query_contacts=1) == (
        "INDETERMINATE_WEAK_DOMAIN_POCKET"
    )
    assert audit.classify_hit(False, 0.20, query_contacts=1) == (
        "WEAK_DOMAIN_NO_POCKET_SUPPORT"
    )
    assert audit.classify_hit(True, 1.0, query_contacts=0) == (
        "NONCONTACT_CANDIDATE_CHAIN"
    )
    assert audit.classify_hit(True, None, query_contacts=1) == "UNRESOLVED_DATA"
    assert audit.call_evidence_class("SUPPORTED_DOMAIN_POCKET_OVERLAP") == (
        "supported"
    )
    assert audit.call_evidence_class("UNRESOLVED_DATA") == "unresolved"

    identity = {"rotation": np.eye(3), "translation": np.zeros(3)}
    coords = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 0.0, 0.0]])
    overlap = audit.pocket_overlap_at_radii(coords, coords, identity)[3.0]
    assert overlap is not None
    assert overlap["primary_pocket_overlap"] == 1.0
    far = coords + np.array([10.0, 0.0, 0.0])
    overlap_far = audit.pocket_overlap_at_radii(coords, far, identity)[3.0]
    assert overlap_far is not None
    assert overlap_far["primary_pocket_overlap"] == 0.0
    assert audit.pocket_overlap_at_radii(coords, coords, None)[3.0] is None


def test_clopper_pearson_exact_boundaries():
    zero = audit.clopper_pearson_interval(0, 97)
    assert zero["lower_95"] == 0.0
    assert zero["upper_95"] == pytest.approx(1.0 - 0.025 ** (1.0 / 97.0))
    assert zero["zero_event_rule"] is True
    full = audit.clopper_pearson_interval(97, 97)
    assert full["upper_95"] == 1.0
    assert full["lower_95"] == pytest.approx(0.025 ** (1.0 / 97.0))
    mid = audit.clopper_pearson_interval(7, 97)
    assert mid["lower_95"] < 7 / 97 < mid["upper_95"]
    assert mid["zero_event_rule"] is False
    assert audit.clopper_pearson_interval(0, 0)["proportion"] is None
    with pytest.raises(ValueError):
        audit.clopper_pearson_interval(2, 1)


def test_case_priority_and_cluster_aggregation_are_fail_closed():
    fixture = {
        "review_ids": ["A1", "A2", "B1"],
        "review_by_pdb": {
            "A1": {
                "primary_representative": "R_A",
                "primary_cluster_loses_all_members": "1",
                "all_flags": "domain30",
            },
            "A2": {
                "primary_representative": "R_A",
                "primary_cluster_loses_all_members": "1",
                "all_flags": "domain30",
            },
            "B1": {
                "primary_representative": "R_B",
                "primary_cluster_loses_all_members": "0",
                "all_flags": "domain30",
            },
        },
        "affected_reps": ["R_A", "R_B"],
        "cluster_members": {"R_A": ["A1", "A2"], "R_B": ["B1"]},
        "losing_reps": ["R_A"],
    }

    def context(pdb_id: str, call: str, overlap: float | None = 0.7) -> dict:
        return {
            "pdb_id": pdb_id,
            "call": call,
            "query_hash": "q",
            "reference_hash": "r",
            "prior_pdb_id": "P1",
            "primary_pocket_overlap": overlap,
            "domain_metrics": {
                "ca_rmsd_angstrom": 1.0,
                "fraction_of_resolved_ca_pairs_within_5A": 1.0,
                "n_resolved_ca_pairs": 60,
            },
            "overlap_by_radius": {
                3.0: {
                    "query_to_reference_atom_fraction": overlap,
                    "reference_to_query_atom_fraction": overlap,
                }
            },
            "contact_metrics": {
                "contact_pair_recall_query": 1.0,
                "contact_pair_recall_reference": 1.0,
                "contact_jaccard_aligned": 1.0,
            },
        }

    contexts = [
        context("A1", "UNRESOLVED_DATA", None),
        context("A1", "SUPPORTED_DOMAIN_POCKET_OVERLAP", 0.8),
        context("A2", "UNRESOLVED_DATA", None),
        context("B1", "NONCONTACT_CANDIDATE_CHAIN", None),
    ]
    rows = audit.aggregate_case_rows(fixture, contexts)
    assert [row["pdb_id"] for row in rows] == ["A1", "A2", "B1"]
    assert [row["case_call"] for row in rows] == [
        "SUPPORTED_OVERLAP",
        "UNRESOLVED",
        "NONCONTACT_CHAIN_ONLY",
    ]
    assert rows[0]["n_hit_instances"] == 2
    assert rows[0]["best_primary_pocket_overlap"] == pytest.approx(0.8)
    assert rows[0]["n_unresolved_hits"] == 1
    clusters = audit.build_cluster_rows(fixture, rows)
    assert [row["primary_representative"] for row in clusters] == ["R_A", "R_B"]
    assert clusters[0]["n_supported_cases"] == 1
    assert clusters[0]["n_unresolved_cases"] == 1
    assert clusters[0]["primary_cluster_loses_all_members"] == 1
    assert clusters[0]["all_cases_resolved_no_supported"] is False
    assert clusters[1]["all_cases_noncontact_only"] is True
    assert clusters[1]["all_cases_resolved_no_supported"] is True
    assert audit.derive_case_call_from_hit_calls(
        ["WEAK_DOMAIN_NO_POCKET_SUPPORT", "UNRESOLVED_DATA"]
    ) == "UNRESOLVED"
    assert audit.derive_case_call_from_hit_calls(
        ["PARTIAL_DOMAIN_POCKET_OVERLAP", "UNRESOLVED_DATA"]
    ) == "INDETERMINATE_OVERLAP"
    assert audit.derive_case_call_from_hit_calls(
        ["NONCONTACT_CANDIDATE_CHAIN"]
    ) == "NONCONTACT_CHAIN_ONLY"


def test_prior_side_selection_requires_exact_reference_chain_and_contact():
    sequence = "ACDEFGHIK"
    coords = np.zeros((9, 3), dtype=float)
    coords[:, 0] = np.arange(9) * 10.0
    chain = _chain(sequence, heavy=coords)
    ligand_coords = np.array(
        [[1.0, 0.0, 0.0], [1.2, 0.0, 0.0], [1.4, 0.0, 0.0],
         [1.6, 0.0, 0.0], [1.8, 0.0, 0.0], [2.0, 0.0, 0.0],
         [2.2, 0.0, 0.0]]
    )
    ligand = audit.Ligand(
        ccd="LIG",
        auth="A",
        label="A",
        seqid="1",
        seqid_num=1,
        heavy=ligand_coords,
        heavy_count=7,
        has_carbon=True,
    )
    structure = audit.StructureData(
        path="x", sha256="", polymer_chains=[chain], ligands=[ligand]
    )
    reference_hash = audit.sha256_text(sequence)
    selected = audit.select_prior_side(
        reference_hash, "P1", structure, sequence, {}
    )
    assert selected["ok"] is True
    assert selected["contact_count"] == 1
    assert selected["ligand"].ccd == "LIG"
    assert selected["ranked_ligands"][0]["contact_count"] == 1
    wrong_hash = audit.select_prior_side("0" * 64, "P1", structure, sequence, {})
    assert wrong_hash["ok"] is False
    assert wrong_hash["reason"] == "reference_sequence_hash_mismatch"
    small_ligand = audit.Ligand(
        ccd="SMALL",
        auth="A",
        label="A",
        seqid="2",
        seqid_num=2,
        heavy=ligand_coords[:5],
        heavy_count=5,
        has_carbon=True,
    )
    no_eligible = audit.StructureData(
        path="x", sha256="", polymer_chains=[chain], ligands=[small_ligand]
    )
    failed = audit.select_prior_side(
        reference_hash, "P1", no_eligible, sequence, {}
    )
    assert failed["ok"] is False
    assert failed["reason"] == "no_eligible_prior_ligand_in_structure"
    far_coords = ligand_coords + 100.0
    far_ligand = audit.Ligand(
        ccd="FAR",
        auth="A",
        label="A",
        seqid="3",
        seqid_num=3,
        heavy=far_coords,
        heavy_count=7,
        has_carbon=True,
    )
    no_contact = audit.StructureData(
        path="x", sha256="", polymer_chains=[chain], ligands=[far_ligand]
    )
    failed_contact = audit.select_prior_side(
        reference_hash, "P1", no_contact, sequence, {}
    )
    assert failed_contact["ok"] is False
    assert failed_contact["reason"] == (
        "no_matching_prior_chain_eligible_ligand_with_contact"
    )


def test_committed_evidence_invariants_and_honest_control_failure():
    assert SUMMARY.exists(), "committed Stage 2.5 W2 summary missing"
    summary = _json(SUMMARY)
    assert summary["schema_id"] == audit.SCHEMA_ID
    assert summary["stage"] == audit.STAGE
    assert summary["audit_execution_status"] == "COMPLETE"
    assert summary["frozen_scope_verification"]["n_review_cases"] == 97
    assert summary["frozen_scope_verification"]["n_frozen_hit_rows"] == 312
    assert summary["frozen_scope_verification"]["n_unique_query_hashes"] == 65
    assert summary["frozen_scope_verification"]["n_unique_reference_hashes"] == 266
    assert summary["frozen_scope_verification"]["n_reference_target_universe"] == 4775
    assert summary["frozen_scope_verification"]["n_affected_primary_clusters"] == 53
    assert (
        summary["frozen_scope_verification"][
            "n_losing_all_members_clusters"
        ]
        == 49
    )
    diag = summary["hit_context_diagnostics"]
    assert diag["n_hit_instances"] == 431
    assert diag["n_unique_frozen_rows"] == 312
    assert diag["n_frozen_rows"] == 312
    assert diag["n_review_cases_covered"] == 97
    # Committed aggregate readings must remain honest (not all-green).
    assert summary["primary_case_statistics"]["raw_counts"] == {
        "SUPPORTED_OVERLAP": 7,
        "INDETERMINATE_OVERLAP": 5,
        "UNRESOLVED": 53,
        "NONCONTACT_CHAIN_ONLY": 0,
        "EVALUATED_NO_SUPPORTED_OVERLAP": 32,
    }
    assert diag["n_unresolved_hit_instances"] == 210
    assert summary["control_panel"]["panel_gate_pass"] is False
    assert summary["control_panel"]["control_pair_count"] == 13
    assert summary["control_panel"]["control_pdb_count"] == 24
    assert summary["control_panel"]["n_gate_pass"] == 11
    assert summary["non_sealing_guard"]["vault_sealed"] is False
    assert summary["non_sealing_guard"]["STAGE2_TRAINING_AUTHORIZED"] is False
    assert summary["non_sealing_guard"]["G4_STATUS"] == "BLOCKED"
    assert summary["non_sealing_guard"]["G6_STATUS"] == "BLOCKED"
    assert all(
        not value
        for value in summary["non_sealing_guard"]["claim_flags"].values()
    )
    assert "not_all_pairs_global_pairwise_search_completeness" in summary[
        "claim_labels"
    ]
    assert "conditional_on_frozen_W3_domain30_hits" in summary["claim_labels"]

    # All committed TSV hashes and row counts must match summary output_hashes.
    expected_rows = {
        "pocket_cases.tsv": 97,
        "pocket_clusters.tsv": 53,
        "pocket_controls.tsv": 13,
        "pocket_hits.tsv": 431,
    }
    for filename, n_rows in expected_rows.items():
        path = E / filename
        assert path.exists()
        assert _sha256(path) == summary["output_hashes"][filename]
        assert len(_tsv(path)) == n_rows
    controls = {row["pair_id"]: row for row in _tsv(E / "pocket_controls.tsv")}
    failed = {
        pair_id
        for pair_id, row in controls.items()
        if row["gate_pass"] != "1"
    }
    assert failed == {"P_02", "P_03"}
    assert controls["P_02"]["observed_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    assert controls["P_03"]["observed_call"] == (
        "INDETERMINATE_WEAK_DOMAIN_POCKET"
    )
    assert controls["N_07"]["observed_call"] == (
        "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    )
    report = (E / "REPORT.ko.md").read_text(encoding="utf-8")
    assert _sha256(SUMMARY) in report
    assert "통제 패널이 일부 실패했다" in report
    assert "not_all_pairs_global_pairwise_search_completeness" in report
    assert "range 0.000 .. 0.952" in report
    assert "disjoint_from_97=True" in report
    assert "P_02" in report and "P_03" in report
