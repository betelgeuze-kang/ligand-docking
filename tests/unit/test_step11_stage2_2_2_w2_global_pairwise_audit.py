"""Unit tests for Stage 2.2.2 W2 global pairwise completeness audit.

CI-safe: tests that read committed evidence need only version-controlled
files; tests that touch local caches/data under
``/home/betelgeuze/.betelgeuze/...`` skip when those artifacts are absent.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

MODULE_PATH = (
    Path(__file__).resolve().parents[2]
    / "benchmarks"
    / "docking_search_v2"
    / "step11_stage2_2_2_global_pairwise_audit.py"
)
EVIDENCE_DIR = (
    Path(__file__).resolve().parents[2]
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
)
EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage2_2_2_w2_global_pairwise_audit.json"
)
EVIDENCE_MD = (
    EVIDENCE_DIR / "step11_stage2_2_2_w2_global_pairwise_audit.md"
)
W3_EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage2_2_w3_leakage_and_attribution.json"
)
G6_MODULE_PATH = (
    Path(__file__).resolve().parents[2]
    / "benchmarks"
    / "docking_search_v2"
    / "step11_g6_sealed_r5_pipeline.py"
)


def _load_module():
    name = "step11_stage2_2_2_global_pairwise_audit_under_test"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def m():
    previous = sys.modules.get("torch", "ABSENT")
    sys.modules.setdefault("torch", None)
    module = _load_module()
    yield module
    if previous == "ABSENT":
        sys.modules.pop("torch", None)
    else:
        sys.modules["torch"] = previous


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


_AA = "ACDEFGHIKLMNPQRSTVWY"


def _pseudo_sequence(name: str, length: int = 60) -> str:
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    state = int.from_bytes(digest, "big")
    chars = []
    for _ in range(length):
        state = (state * 6364136223846793005 + 1442695040888963407) % (
            1 << 64
        )
        chars.append(_AA[(state >> 32) % len(_AA)])
    return "".join(chars)


def _mutate_keep_fraction(sequence: str, keep: int) -> str:
    """Replace all but ``keep`` positions with different residues."""

    chars = list(sequence)
    cutoff = len(sequence) - keep
    for index in range(cutoff):
        current = chars[index]
        chars[index] = _AA[(_AA.index(current) + 7) % len(_AA)]
    return "".join(chars)


# ---------------------------------------------------------------------------
# (a) Exact 1-mer composition upper bound
# ---------------------------------------------------------------------------


def test_composition_upper_bound_exact_edge_cases(m):
    # Equality at the 0.30 threshold must NEVER be pruned (strict < only).
    assert m.composition_match_upper_bound(
        "AAACCCCCCC", "AAADDDDDDD"
    ) == (3, 10)
    assert (
        m.composition_bound_cannot_reach(
            "AAACCCCCCC", "AAADDDDDDD", 0.30
        )
        is False
    )

    # Disjoint compositions are provably below threshold.
    assert m.composition_match_upper_bound("AAAA", "CCCC") == (0, 4)
    assert (
        m.composition_bound_cannot_reach("AAAA", "CCCC", 0.30) is True
    )

    # Denominator uses max(1, min(len_a, len_b)), including empty input.
    assert m.composition_match_upper_bound("", "ACDE") == (0, 1)
    assert m.composition_match_upper_bound("", "") == (0, 1)

    # Nonstandard residues (U, B, Z, X, ...) are counted, not ignored.
    assert m.composition_match_upper_bound("UUUUX", "BBUUX") == (3, 5)
    assert m.composition_match_upper_bound("BBZ", "BBZ") == (3, 3)


def test_composition_upper_bound_never_falsely_prunes_true_hits(m):
    # Construct a pair with >= 0.30 frozen-G6 global identity.
    qseq = _pseudo_sequence("query-synthetic", 60)
    tseq = _mutate_keep_fraction(qseq, keep=21)
    actual = m.global_pairwise_identity(qseq, tseq)
    assert actual >= 0.30
    assert m.composition_bound_cannot_reach(qseq, tseq, 0.30) is False

    # Identical sequences: bound is 1.0 and identity is 1.0.
    assert (
        m.composition_match_upper_bound(qseq, qseq)
        == (len(qseq), len(qseq))
    )
    assert m.composition_bound_cannot_reach(qseq, qseq, 0.30) is False

    # Property sweep: the 1-mer bound is never below the actual identity.
    for index in range(12):
        a = _pseudo_sequence(f"prop-a-{index}", 35)
        b = _mutate_keep_fraction(a, keep=12 + (index % 4))
        identity = m.global_pairwise_identity(a, b)
        bound = m.composition_upper_bound_ratio(a, b)
        assert bound + 1e-12 >= identity
        if identity >= 0.30:
            assert (
                m.composition_bound_cannot_reach(a, b, 0.30) is False
            )


# ---------------------------------------------------------------------------
# (b) Fail-closed empty-target guard
# ---------------------------------------------------------------------------


def test_fail_closed_empty_target_guard(m):
    queries = {"q1": "ACDE"}
    with pytest.raises(
        RuntimeError, match="target_records_empty_despite_referenced_targets"
    ):
        m.verify_global_pairwise_inputs_nonempty(
            queries, {0: {"t1"}}, {}
        )
    with pytest.raises(RuntimeError, match="empty_query_records"):
        m.verify_global_pairwise_inputs_nonempty(
            {}, {0: {"t1"}}, {"t1": "AAAA"}
        )
    with pytest.raises(RuntimeError, match="empty_target_records"):
        m.verify_global_pairwise_inputs_nonempty(queries, {}, {})
    with pytest.raises(
        RuntimeError, match="target_records_empty_despite_referenced_targets"
    ):
        m.verify_global_pairwise_inputs_nonempty(
            queries, {"q1": {"t1", "t2"}}, []
        )

    counts = m.verify_global_pairwise_inputs_nonempty(
        queries,
        {0: {"t1"}, 1: ["t2"]},
        {"t1": "AAAA", "t2": "CCCC"},
    )
    assert counts == {
        "query_record_count": 1,
        "referenced_target_count": 2,
        "resolved_target_record_count": 2,
    }


# ---------------------------------------------------------------------------
# (c) Clopper-Pearson bound
# ---------------------------------------------------------------------------


def test_clopper_pearson_upper_bound(m):
    assert m.clopper_pearson_upper(0, 0) == 1.0
    assert m.clopper_pearson_upper(5, 5) == 1.0
    assert m.clopper_pearson_upper(0, 100) == pytest.approx(
        1.0 - 0.05 ** (1.0 / 100.0), abs=1e-9
    )
    assert m.clopper_pearson_upper(0, 2000) == pytest.approx(
        1.0 - 0.05 ** (1.0 / 2000.0), abs=1e-9
    )
    values = [
        m.clopper_pearson_upper(k, 200, 0.95)
        for k in (0, 1, 5, 20, 100, 199, 200)
    ]
    assert all(0.0 <= v <= 1.0 for v in values)
    assert values == sorted(values)
    assert m.clopper_pearson_upper(0, 100) > m.clopper_pearson_upper(
        0, 1000
    )
    for bad_args in ((-1, 10), (11, 10), (1, -2)):
        with pytest.raises(ValueError):
            m.clopper_pearson_upper(*bad_args)
    with pytest.raises(ValueError):
        m.clopper_pearson_upper(1, 10, 1.5)

    # Cross-check against SciPy when available.
    try:
        from scipy import stats as scipy_stats
    except Exception:
        scipy_stats = None
    if scipy_stats is not None:
        for k, n in ((0, 100), (5, 100), (71, 2000), (1, 3)):
            expected = float(
                scipy_stats.beta.ppf(0.95, k + 1, n - k)
            )
            assert m.clopper_pearson_upper(k, n, 0.95) == pytest.approx(
                expected, abs=1e-8
            )


# ---------------------------------------------------------------------------
# (d) Synthetic missed-hit detection
# ---------------------------------------------------------------------------


def test_synthetic_missed_hit_detection(m, tmp_path):
    q_hit = _pseudo_sequence("synthetic-hit-query", 60)
    t_hit = _mutate_keep_fraction(q_hit, keep=21)
    q_other = _pseudo_sequence("synthetic-other-query", 45)
    t_other = _pseudo_sequence("synthetic-other-target", 55)
    queries = {"q_hit": q_hit, "q_other": q_other}
    targets = {"t_hit": t_hit, "t_other": t_other}
    identity = m.global_pairwise_identity(q_hit, t_hit)
    assert identity >= 0.30

    # Baseline pre-screen only saw an unrelated pair; the synthetic hit pair
    # falls into the remaining unscreened category and is then detected.
    classified = m.classify_pair_categories(
        ["q_hit", "q_other"],
        ["t_hit", "t_other"],
        queries,
        targets,
        baseline_pairs=[("q_other", "t_other")],
        permissive_pairs=[("q_other", "t_other")],
        min_identity=0.30,
    )
    assert ("q_hit", "t_hit") in classified["remaining_pairs"]
    assert classified["counts"]["baseline_prescreened"] == 1
    assert classified["counts"]["remaining_unscreened"] >= 1

    guard = m.verify_global_pairwise_inputs_nonempty(
        queries,
        {"q_hit": {"t_hit"}, "q_other": {"t_other"}},
        targets,
    )
    assert guard["resolved_target_record_count"] == 2

    evaluation = m.evaluate_global_pairwise_pairs(
        classified["remaining_pairs"], queries, targets
    )
    hit_pairs = {
        (hit["query_hash"], hit["target_hash"])
        for hit in evaluation["hits"]
    }
    assert ("q_hit", "t_hit") in hit_pairs
    assert evaluation["identities"][("q_hit", "t_hit")] == pytest.approx(
        identity, abs=1e-12
    )

    # Also verify the Layer-1 "newly discovered permissive pair" path.
    permissive_class = m.classify_pair_categories(
        ["q_hit"],
        ["t_hit"],
        queries,
        targets,
        baseline_pairs=[],
        permissive_pairs=[("q_hit", "t_hit")],
        min_identity=0.30,
    )
    assert permissive_class["counts"]["layer1_permissive_new"] == 1
    permissive_eval = m.evaluate_global_pairwise_pairs(
        [("q_hit", "t_hit")], queries, targets
    )
    assert permissive_eval["hits"][0]["identity"] >= 0.30

    # Exact equivalence with frozen G6 compute_global_pairwise_rejections.
    spec = importlib.util.spec_from_file_location(
        "step11_g6_sealed_r5_pipeline_under_test", G6_MODULE_PATH
    )
    assert spec is not None and spec.loader is not None
    g6 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g6)
    qpath = tmp_path / "synthetic_query.fasta"
    tpath = tmp_path / "synthetic_target.fasta"
    qpath.write_text(
        f">q0|SYNTH|full|0\n{q_hit}\n", encoding="utf-8"
    )
    tpath.write_text(f">synth_t0\n{t_hit}\n", encoding="utf-8")
    g6_result = g6.compute_global_pairwise_rejections(
        [0],
        qpath,
        tpath,
        {0: {"synth_t0"}},
        min_identity=0.30,
    )
    assert 0 in g6_result["rejected_candidate_indices"]
    assert g6_result["max_global_identity"] == pytest.approx(
        identity, abs=1e-12
    )


# ---------------------------------------------------------------------------
# (e) Zero-Torch import
# ---------------------------------------------------------------------------


def test_zero_torch_import_clean():
    previous = sys.modules.get("torch", "ABSENT")
    sys.modules["torch"] = None
    name = "step11_stage2_2_2_global_pairwise_audit_zero_torch_check"
    try:
        spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        assert sys.modules.get("torch") is None
        assert module.verify_non_sealing_guard(
            tmp_path_vault_root()
        )["zero_torch_runtime"] is True
        assert module.CLAIM_FLAGS == {
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
            "scientific_validity_green": False,
            "product_qualified": False,
        }
    finally:
        sys.modules.pop(name, None)
        if previous == "ABSENT":
            sys.modules.pop("torch", None)
        else:
            sys.modules["torch"] = previous


def tmp_path_vault_root() -> Path:
    return Path("/nonexistent-stage2-2-2-vault-root")


# ---------------------------------------------------------------------------
# (f) CI-safe committed evidence validation
# ---------------------------------------------------------------------------


def test_committed_evidence_validation(m):
    assert EVIDENCE_JSON.is_file()
    assert EVIDENCE_MD.is_file()
    assert EVIDENCE_JSON.stat().st_size < 2 * 1024 * 1024
    assert EVIDENCE_MD.stat().st_size < 2 * 1024 * 1024

    raw_text = EVIDENCE_JSON.read_text(encoding="utf-8")
    assert "NaN" not in raw_text and "Infinity" not in raw_text
    ev = json.loads(raw_text)
    assert ev["schema_id"] == (
        "betelgeuze.step11_stage2_2_2_w2_global_pairwise_audit/1.0.0"
    )
    assert ev["status"] == "COMPLETED"
    assert ev["label"] == "RESEARCH_DISCOVERY_ONLY_ZERO_TRAINING_NO_SEAL"
    assert ev["locked_v1_exists"] is False
    assert ev["vault_sealed"] is False
    assert ev["STAGE2_TRAINING_AUTHORIZED"] is False
    assert ev["G4_STATUS"] == "BLOCKED"
    assert ev["G6_STATUS"] == "BLOCKED"
    assert ev["claim_flags"] == {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    guard = ev["guard"]
    assert guard["locked_v1_exists"] is False
    assert guard["locked_v1_absent"] is True
    assert guard["vault_sealed"] is False
    assert guard["zero_torch_runtime"] is True
    assert guard["network_calls"] == 0
    assert guard["mmcif_downloads"] == 0
    assert guard["docking_runs_executed"] == 0
    assert guard["model_inferences_executed"] == 0
    assert guard["gpu_jobs"] == 0
    assert guard["max_mmseqs_threads"] == 2
    assert guard["G4_STATUS"] == "BLOCKED"
    assert guard["G6_STATUS"] == "BLOCKED"

    prov = ev["input_provenance"]
    assert prov["mmseqs_binary"]["sha256"] == (
        "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
    )
    assert prov["ref_full_fasta"]["sha256"] == (
        "c116310396247680d71b387358f4664b7485bb7854931dfa8536343dd078e9d6"
    )
    assert prov["w3_evidence"]["sha256"] == _sha256_file(W3_EVIDENCE_JSON)
    derived = prov["derived_counts"]
    assert derived["clean_pdb_count"] == 277
    assert derived["representative_pdb_count"] == 101
    assert derived["clean_unique_sequence_count"] == 134
    assert derived["representative_unique_sequence_count"] == 107
    assert derived["strict_prior_g4_reference_count"] == 4775
    assert derived["clean_cross_reference_pair_universe"] == 639850
    assert derived["representative_cross_reference_pair_universe"] == 510925

    base = ev["baseline_w3_prescreen"]
    reported = base["w3_reported"]
    assert reported["strict_global_pairwise_aligned_pairs"] == 5591
    assert reported["strict_global_pairwise_target_sequence_count"] == 1877
    assert reported["strict_global_pairwise_query_sequence_count"] == 655
    assert reported["w3_total_possible_prescreen_pair_space"] == 3127625
    reconstructed = base["reconstructed_clean_unique_sequence_prescreen"]
    assert reconstructed["baseline_pairs"] == 1030
    assert reconstructed["baseline_pairs_representatives"] == 857
    reverify = base["baseline_reverification_with_frozen_g6"]
    assert reverify["aligned_pairs"] == 1030
    assert reverify["hits_ge_0_30"] == 0
    assert reverify["max_identity"] < 0.30

    l1 = ev["layer1_permissive_mmseqs"]
    assert l1["default_unique_pairs"] == 28568
    assert l1["seq_id_mode_1_unique_pairs"] == 558
    assert l1["intersection_unique_pairs"] == 558
    assert l1["union_unique_pairs"] == 28568
    assert l1["new_pairs_not_in_w3_e10_prescreen"] == 27538
    assert l1["new_pairs_aligned_with_frozen_g6"] == 27538
    assert l1["new_pairs_hits_ge_0_30"] == 130
    assert len(l1["new_pairs_hit_records"]) == 130
    assert l1["input_nonempty_guard"]["query_record_count"] == 134

    l2 = ev["layer2_composition_audit"]
    assert l2["clean_partition"] == {
        "baseline_prescreened": 1030,
        "layer1_permissive_new": 27538,
        "composition_pruned": 2345,
        "remaining_unscreened": 608937,
    }
    assert l2["representative_partition"] == {
        "baseline_prescreened": 857,
        "layer1_permissive_new": 22037,
        "composition_pruned": 2089,
        "remaining_unscreened": 485942,
    }
    assert sum(l2["clean_partition"].values()) == 639850
    assert sum(l2["representative_partition"].values()) == 510925
    assert l2["raw_composition_pruned_clean"] == 2345
    assert l2["raw_composition_pruned_representatives"] == 2089
    assert l2["category_sum_check_clean"] is True
    assert l2["category_sum_check_representatives"] is True
    assert l2["mode"] == "deterministic_stratified_sample"
    assert l2["exhaustive_remaining_selected"] is False
    assert l2["top_ub_sample_aligned"] == 5000
    assert l2["uniform_random_sample_aligned"] == 2000
    assert l2["uniform_random_seed"] == 20261227
    assert l2["union_sample_aligned"] == 6982
    assert l2["union_sample_hits"] == 1436
    assert l2["layer2_hits_ge_0_30"] == 1436
    expected_cp = m.clopper_pearson_upper(
        l2["uniform_random_sample_hits"],
        l2["uniform_random_sample_aligned"],
        0.95,
    )
    assert l2["clopper_pearson_one_sided_95_upper_miss_rate"] == (
        pytest.approx(round(expected_cp, 12), abs=1e-12)
    )
    assert l2["projected_residual_misses_upper_95"] == math.ceil(
        expected_cp * l2["remaining_unscreened_pairs"]
    )

    miss = ev["missed_hits_analysis"]
    assert miss["misses_discovered"] is True
    assert miss["zero_missed_hits"] is False
    assert miss["total_unique_hit_pairs"] == 1566
    assert len(miss["all_discovered_hit_pairs"]) == 1566
    assert sum(miss["total_hit_pairs_by_source"].values()) == 1566
    assert miss["newly_rejected_clean_structure_count"] == 140
    assert miss["remaining_clean_structure_count"] == 137
    assert len(miss["affected_clean_pdb_ids"]) == 140
    assert len(miss["hit_structures"]) == 140
    assert miss["newly_rejected_representative_count"] == 62
    assert len(miss["affected_representative_pdb_ids"]) == 62
    assert (
        miss["newly_rejected_clean_structure_count"]
        + miss["remaining_clean_structure_count"]
        == 277
    )
    cluster_membership = miss["original_final_cluster_impact"]
    assert cluster_membership["original_cluster_count"] == 101
    assert cluster_membership["clusters_with_any_rejected_member_count"] == 64
    assert cluster_membership["clusters_fully_eliminated_count"] == 61
    assert cluster_membership["clusters_fully_unaffected_count"] == 37
    assert (
        cluster_membership[
            "clusters_partially_surviving_with_rejected_member_count"
        ]
        == 3
    )
    assert (
        cluster_membership[
            "clusters_surviving_under_discovered_hits_only_count"
        ]
        == 40
    )
    for rec in miss["all_discovered_hit_pairs"]:
        assert rec["identity"] >= 0.30
        assert rec["query_length"] > 0 and rec["target_length"] > 0
        assert rec["pdb_ids"]
        assert set(rec["pdb_ids"]) <= set(
            miss["affected_clean_pdb_ids"]
        )
        assert set(rec["representative_pdb_ids"]) <= set(
            miss["affected_representative_pdb_ids"]
        )
    for record in miss["hit_structures"]:
        assert record["worst_global_identity"] >= 0.30
        assert record["worst_query_length"] > 0
        assert record["worst_target_length"] > 0
        assert record["is_representative"] is (
            record["pdb_id"]
            in set(miss["affected_representative_pdb_ids"])
        )

    ci = miss["cluster_impact_recomputation"]
    assert ci["full_277_w3_reproduction_check"]["matched"] is True
    assert ci["full_277_w3_reproduction_check"]["computed_K_realized"] == 101
    assert (
        ci["full_277_w3_reproduction_check"]["w3_K_realized"] == 101
    )
    rem = ci["remaining_after_discovered_miss_rejections"]
    assert rem["clean_structure_count"] == 137
    assert rem["recomputed_K_realized"] == 40
    assert rem["delta_K_vs_w3_101"] == -61
    assert len(rem["representative_pdb_ids"]) == 40
    assert "residual" in rem["impact_scope_note"]

    scope = ev["honest_scope_classification"]
    assert scope["w3_prior_claim_boundary"] == "prescreened_global_pairwise"
    assert scope["certified_scope_label"] in scope["possible_labels"]
    assert scope["certified_scope_label"] == (
        "expanded_permissive_and_composition_audited"
    )
    assert scope["exhaustive_all_pairs"] is False
    assert scope["w3_original_claim_still_valid"] is False
    assert scope["residual_unscreened_pairs"] == 601955
    assert scope["clopper_pearson_one_sided_95_upper_miss_rate"] == (
        pytest.approx(round(expected_cp, 12), abs=1e-12)
    )
    assert "INVALIDATED" in scope["statement"]
    assert "expanded_permissive_and_composition_audited" in scope["statement"]

    md_text = EVIDENCE_MD.read_text(encoding="utf-8")
    assert "None" not in md_text
    assert ev["schema_id"] in md_text
    assert "expanded_permissive_and_composition_audited" in md_text
    assert "INVALIDATED" in md_text
    assert "639,850" in md_text
    assert "1,566" in md_text


def test_local_input_provenance_matches_if_present():
    if not EVIDENCE_JSON.is_file():
        pytest.skip("committed evidence JSON absent")
    ev = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    prov = ev["input_provenance"]
    keys = ("w2_detail", "manifest", "option_a_fasta", "ref_full_fasta")
    paths = {key: Path(prov[key]["path"]) for key in keys}
    missing = [str(p) for p in paths.values() if not p.is_file()]
    if missing:
        pytest.skip(f"local inputs absent: {missing[:2]}")
    for key, path in paths.items():
        assert _sha256_file(path) == prov[key]["sha256"]
    for key in ("w3_evidence",):
        path = Path(prov[key]["path"])
        if path.is_file():
            assert _sha256_file(path) == prov[key]["sha256"]
