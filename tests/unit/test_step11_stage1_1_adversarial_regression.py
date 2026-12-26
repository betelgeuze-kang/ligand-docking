"""Step 11 Stage 1.1 W2 adversarial regression suite (pure stdlib tests).

Covers P0-01a/b/c/d, P0-02, P0-03, P1-01, P1-03, and P1-04 against the
frozen Day-0 governance contract and shared sequence-alignment core.
No raw data or binaries are written into the repository.
"""

from __future__ import annotations

from collections import defaultdict
import importlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import step11_data_governance as governance  # noqa: E402
import step11_sequence_alignment_core as core  # noqa: E402

EVIDENCE_DIR = BENCH_DIR / "evidence"
V1_MANIFEST = EVIDENCE_DIR / "step11_stage1_w1_g4_splits_manifest.json"
V2_MANIFEST = (
    EVIDENCE_DIR / "step11_stage1_1_w1_g4_unified_splits_v2.json"
)
W3_EVIDENCE = EVIDENCE_DIR / "step11_stage1_w3_g6_sealed_r5_lock1.json"
G4_MODULE_PATH = BENCH_DIR / "step11_g4_bindingdb_pipeline.py"
G6_BUILDER_PATH = BENCH_DIR / "step11_g6_sealed_r5_builder.py"
G6_PIPELINE_PATH = BENCH_DIR / "step11_g6_sealed_r5_pipeline.py"
CANDIDATE_DEDUPED_PATH = Path(
    os.environ.get(
        "STEP11_G4_CANDIDATE_DEDUPED",
        "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/"
        "candidate_deduped.json",
    )
)

REQUIRED_CLAIM_FLAGS = (
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
)
ALL_FALSE = {key: False for key in REQUIRED_CLAIM_FLAGS}
REQUIRED_RUN_KEYS = (
    "docking_runs_executed",
    "model_inferences_executed",
    "rmsd_evaluations_executed",
)
CORE_REEXPORT_SYMBOLS = (
    "parse_mmseqs_file",
    "parse_mmseqs_rows",
    "aligned_span",
    "span_coverage",
    "is_full_chain_hit",
    "is_local_hit",
    "build_connected_components",
    "build_multimodal_components",
)
G4_CHECK_NAMES = {
    "license_cleared",
    "license_rejected_leaked_zero",
    "mmseqs_attestation_ok",
    "leakage_audit_executed",
    "retained_leakage_zero",
    "unified_split_audit_pass",
    "unified_split_violations_zero",
    "binding_site_coverage_verified_3d_complete",
    "tier_a_eval_assays_valid",
    "min_eval_n_official_valid",
    "tier_a_eval_unique_groups_consistent",
    "tier_a_eval_min_n_met",
}
G4_FAILED_CODES = {
    "license_not_cleared",
    "license_rejected_leaked_nonzero",
    "mmseqs_attestation_not_ok",
    "leakage_audit_not_executed",
    "retained_leakage_nonzero",
    "unified_split_audit_not_pass",
    "unified_split_violations_present",
    "binding_site_coverage_not_verified_3d_complete",
    "tier_a_eval_assays_invalid",
    "min_eval_n_below_official_floor",
    "tier_a_eval_unique_groups_inconsistent",
    "tier_a_eval_min_n_not_met",
}
VIOLATION_COUNT_KEYS = (
    "pdb_id_overlap",
    "ligand_exact_inchikey_overlap",
    "ligand_exact_canonical_smiles_overlap",
    "ligand_ecfp4_tanimoto_overlap",
    "sequence_component_overlap",
    "binding_site_overlap",
    "group_id_split_conflict",
    "record_schema_violation",
    "unresolved_edge_violation",
)


def _record(
    group_id: str,
    split: str,
    *,
    pdbs: list[str] | None = None,
    inchikey: str | None = None,
    smiles: str | None = "CCO",
    seq_hashes: list[str] | None = None,
    site_hashes: list[str] | None = None,
    tier: str = "Tier-A_Strict",
    assay_type: str = "Ki",
) -> dict:
    record = {
        "group_id": group_id,
        "split": split,
        "verified_pdb_ids": [f"pdb_{group_id}"] if pdbs is None else pdbs,
        "ligand_inchikey": f"IK_{group_id}" if inchikey is None else inchikey,
        "target_sequence_hashes": (
            [f"seq_{group_id}"] if seq_hashes is None else seq_hashes
        ),
        "tier": tier,
        "assay_type": assay_type,
    }
    if smiles is not None:
        record["ligand_canonical_smiles"] = smiles
    if site_hashes is not None:
        record["binding_site_sequence_hashes"] = site_hashes
    return record


def _base_g4_inputs() -> dict:
    return {
        "license_result": {"cleared": True, "rejected_leaked": 0},
        "mmseqs_attestation": {"ok": True},
        "leakage_audit_result": {
            "executed": True,
            "retained_violations": 0,
        },
        "unified_split_audit": {
            "pass": True,
            "violations": [],
            "unique_group_count": 500,
            "records_match_unique_groups": True,
            "unique_tier_a_eval_counts": {"Kd": 250, "Ki": 250},
            "records_split_digest_sha256": "1" * 64,
            "records_content_digest_sha256": "2" * 64,
            "audit_inputs_digest_sha256": "3" * 64,
            "audit_protocol_digest_sha256": governance.G4_OFFICIAL_AUDIT_PROTOCOL_DIGEST_SHA256,
        },
        "binding_site_coverage_status": "VERIFIED_3D_COMPLETE",
        "tier_a_eval_counts": {"Kd": 250, "Ki": 250},
        "min_eval_n": 200,
    }


def _structured_vault_verification(
    manifest_sha256: str = "b" * 64,
    vault_dir: str = "/tmp/mock_locked_v1",
) -> dict:
    return {
        "ok": True,
        "lock_state": "LOCK1_UNTOUCHED",
        "runs": {
            "docking_runs_executed": 0,
            "model_inferences_executed": 0,
            "rmsd_evaluations_executed": 0,
        },
        "manifest_path": f"{vault_dir}/manifest.json",
        "manifest_sha256": manifest_sha256,
        "vault_dir": vault_dir,
        "files_checked": 150,
        "all_files_exist": True,
        "all_files_read_only": True,
        "all_sha256_match": True,
        **ALL_FALSE,
    }


def _has_core_reference(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        return (
            "step11_sequence_alignment_core"
            in path.read_text(encoding="utf-8")
        )
    except OSError:  # pragma: no cover - unreadable file
        return False


def _import_updated_module(path: Path, module_name: str):
    if not _has_core_reference(path):
        pytest.skip(
            f"{module_name} is old/absent in pre-merge worktree; "
            "integration assertion runs on merged main"
        )
    if module_name not in sys.modules:
        importlib.import_module(module_name)
    return sys.modules[module_name]


# ---------------------------------------------------------------------------
# P0-01a: exact ligand InChIKey across splits blocks G4
# ---------------------------------------------------------------------------


def test_p0_01a_same_ligand_inchikey_across_splits_blocks_g4() -> None:
    ik = "CSFKTRORRCGDRY-XLIONFOSSA-N"
    smiles = "CC(=O)Oc1ccccc1C(=O)O"
    records = [
        _record(
            "G4_3UFU",
            "train",
            pdbs=["3ufu"],
            inchikey=ik,
            smiles=smiles,
            seq_hashes=["seq_train_3ufu"],
            tier="Tier-A_Strict",
            assay_type="Kd",
        ),
        _record(
            "G4_4CX3",
            "independent_eval",
            pdbs=["4cx3"],
            inchikey=ik,
            smiles=smiles,
            seq_hashes=["seq_eval_4cx3"],
            tier="Tier-A_Strict",
            assay_type="Kd",
        ),
    ]
    result = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert result["pass"] is False
    types = {item["type"] for item in result["violations"]}
    assert "ligand_exact_inchikey_overlap" in types
    assert "ligand_exact_canonical_smiles_overlap" in types
    ik_violations = [
        item
        for item in result["violations"]
        if item["type"] == "ligand_exact_inchikey_overlap"
    ]
    assert len(ik_violations) == 1
    violation = ik_violations[0]
    assert violation["split_a"] == "train"
    assert violation["split_b"] == "independent_eval"
    assert violation["details"]["ligand_inchikey"] == ik
    assert violation["details"]["group_ids"] == ["G4_3UFU", "G4_4CX3"]
    assert result["counts_by_type"]["pdb_id_overlap"] == 0

    gate_inputs = _base_g4_inputs()
    gate_inputs["unified_split_audit"] = result
    gate = governance.evaluate_g4_promotion_gate(**gate_inputs)
    assert gate["G4_TIER_A_STRICT"] != "PASS"
    assert gate["verdict"] == "BLOCKED"
    assert gate["G4_TIER_A_STRICT_PASS"] is False
    assert gate["passed"] is False
    assert "unified_split_audit_not_pass" in gate["failed_checks"]
    assert "unified_split_violations_present" in gate["failed_checks"]


# ---------------------------------------------------------------------------
# P0-01b: cross-tier / cross-assay sequence cluster movement
# ---------------------------------------------------------------------------


def test_p0_01b_cross_tier_assay_shared_sequence_hash_fails() -> None:
    records = [
        _record(
            "EVAL_TIER_A_KI",
            "independent_eval",
            pdbs=["4cx3"],
            inchikey="IK_EVAL",
            smiles="CCO",
            seq_hashes=["seq_shared_cluster"],
            tier="Tier-A_Strict",
            assay_type="Ki",
        ),
        _record(
            "TRAIN_TIER_B_KD",
            "train",
            pdbs=["3ufu"],
            inchikey="IK_TRAIN",
            smiles="CCN",
            seq_hashes=["seq_shared_cluster"],
            tier="Tier-B_Relaxed-Conditions",
            assay_type="Kd",
        ),
    ]
    result = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert result["pass"] is False
    seq_violations = [
        item
        for item in result["violations"]
        if item["type"] == "sequence_component_overlap"
    ]
    assert len(seq_violations) == 1
    violation = seq_violations[0]
    assert violation["split_a"] == "train"
    assert violation["split_b"] == "independent_eval"
    assert set(violation["details"]["group_ids"]) == {
        "EVAL_TIER_A_KI",
        "TRAIN_TIER_B_KD",
    }
    assert "seq_shared_cluster" in violation["details"][
        "cross_split_sequence_hashes"
    ]
    assert "Tier-A_Strict" in violation["details"]["tiers"]
    assert "Tier-B_Relaxed-Conditions" in violation["details"]["tiers"]
    assert set(violation["details"]["assay_types"]) == {"Kd", "Ki"}
    assert result["counts_by_type"]["pdb_id_overlap"] == 0
    assert result["counts_by_type"]["ligand_exact_inchikey_overlap"] == 0


@pytest.mark.parametrize(
    "sequence_edges",
    [
        [("EVAL_TIER_A_KI", "TRAIN_TIER_B_KD")],
        [{"source": "EVAL_TIER_A_KI", "target": "TRAIN_TIER_B_KD"}],
        [("seq_eval_only", "seq_train_only")],
        [{"source": "seq_eval_only", "target": "TRAIN_TIER_B_KD"}],
    ],
)
def test_p0_01b_cross_tier_assay_explicit_sequence_edge_fails(
    sequence_edges: list,
) -> None:
    records = [
        _record(
            "EVAL_TIER_A_KI",
            "independent_eval",
            pdbs=["4cx3"],
            inchikey="IK_EVAL",
            smiles="CCO",
            seq_hashes=["seq_eval_only"],
            tier="Tier-A_Strict",
            assay_type="Ki",
        ),
        _record(
            "TRAIN_TIER_B_KD",
            "train",
            pdbs=["3ufu"],
            inchikey="IK_TRAIN",
            smiles="CCN",
            seq_hashes=["seq_train_only"],
            tier="Tier-B_Relaxed-Conditions",
            assay_type="Kd",
        ),
    ]
    result = governance.verify_unified_split_independence(
        records,
        sequence_edges=sequence_edges,
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert result["pass"] is False
    seq_violations = [
        item
        for item in result["violations"]
        if item["type"] == "sequence_component_overlap"
    ]
    assert len(seq_violations) == 1
    violation = seq_violations[0]
    assert violation["split_a"] == "train"
    assert violation["split_b"] == "independent_eval"
    assert set(violation["details"]["group_ids"]) == {
        "EVAL_TIER_A_KI",
        "TRAIN_TIER_B_KD",
    }
    assert violation["details"]["sequence_edges"] == [
        ["EVAL_TIER_A_KI", "TRAIN_TIER_B_KD"]
    ]
    assert result["counts_by_type"]["unresolved_edge_violation"] == 0


# ---------------------------------------------------------------------------
# P0-01c: ECFP4 Tanimoto threshold behavior across / within splits
# ---------------------------------------------------------------------------


def test_p0_01c_ecfp4_tanimoto_threshold_across_splits() -> None:
    records = [
        _record(
            "TRAIN_LIG",
            "train",
            pdbs=["3ufu"],
            inchikey="IK_TRAIN",
            smiles="CCO",
            seq_hashes=["seq_t"],
        ),
        _record(
            "EVAL_LIG",
            "independent_eval",
            pdbs=["4cx3"],
            inchikey="IK_EVAL",
            smiles="CCN",
            seq_hashes=["seq_e"],
        ),
    ]
    high = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[
            {
                "source": "TRAIN_LIG",
                "target": "EVAL_LIG",
                "tanimoto": 0.86,
            }
        ],
    )
    assert high["pass"] is False
    assert high["counts_by_type"]["ligand_ecfp4_tanimoto_overlap"] == 1
    violation = [
        item
        for item in high["violations"]
        if item["type"] == "ligand_ecfp4_tanimoto_overlap"
    ][0]
    assert violation["split_a"] == "train"
    assert violation["split_b"] == "independent_eval"
    assert violation["details"]["tanimoto"] == pytest.approx(0.86)

    tuple_edge = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[("IK_TRAIN", "IK_EVAL", 0.90)],
    )
    assert tuple_edge["pass"] is False
    assert (
        tuple_edge["counts_by_type"]["ligand_ecfp4_tanimoto_overlap"]
        == 1
    )
    exact_boundary = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[
            {"source": "TRAIN_LIG", "target": "EVAL_LIG", "tanimoto": 0.85}
        ],
    )
    assert exact_boundary["pass"] is False
    assert (
        exact_boundary["counts_by_type"][
            "ligand_ecfp4_tanimoto_overlap"
        ]
        == 1
    )

    below = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[
            {"source": "TRAIN_LIG", "target": "EVAL_LIG", "tanimoto": 0.84}
        ],
    )
    assert below["pass"] is True
    assert below["violations"] == []
    assert below["counts_by_type"]["ligand_ecfp4_tanimoto_overlap"] == 0

    custom_threshold = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[
            {"source": "TRAIN_LIG", "target": "EVAL_LIG", "tanimoto": 0.84}
        ],
        min_tanimoto=0.80,
    )
    assert custom_threshold["pass"] is False
    assert (
        custom_threshold["counts_by_type"]["ligand_ecfp4_tanimoto_overlap"]
        == 1
    )

    same_split_records = [
        _record(
            "TRAIN_A",
            "train",
            pdbs=["3ufu"],
            inchikey="IK_A",
            smiles="CCO",
            seq_hashes=["seq_a"],
        ),
        _record(
            "TRAIN_B",
            "train",
            pdbs=["4cx3"],
            inchikey="IK_B",
            smiles="CCN",
            seq_hashes=["seq_b"],
        ),
    ]
    same_split = governance.verify_unified_split_independence(
        same_split_records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[
            {"source": "TRAIN_A", "target": "TRAIN_B", "tanimoto": 0.90}
        ],
    )
    assert same_split["pass"] is True
    assert same_split["violations"] == []


@pytest.mark.parametrize(
    "min_tanimoto",
    [None, True, False, "0.85", -0.1, 1.1, float("nan"), float("inf")],
)
def test_p0_01c_invalid_min_tanimoto_fails_closed(
    min_tanimoto: object,
) -> None:
    with pytest.raises(ValueError):
        governance.verify_unified_split_independence(
            [],
            sequence_edges=[],
            site_edges=[],
            ligand_tanimoto_edges=[],
            min_tanimoto=min_tanimoto,
        )


@pytest.mark.parametrize(
    "edge",
    [
        {"source": "TRAIN_LIG", "target": "EVAL_LIG"},
        {"source": "TRAIN_LIG", "target": "EVAL_LIG", "tanimoto": None},
        {"source": "TRAIN_LIG", "target": "EVAL_LIG", "tanimoto": True},
        {"source": "TRAIN_LIG", "target": "EVAL_LIG", "tanimoto": "0.90"},
        {"source": "TRAIN_LIG", "target": "EVAL_LIG", "tanimoto": 1.5},
        {"source": "MISSING", "target": "EVAL_LIG", "tanimoto": 0.90},
        ("TRAIN_LIG", "EVAL_LIG"),
        "not-an-edge",
    ],
)
def test_p0_01c_invalid_or_unresolved_tanimoto_edge_fails_closed(
    edge: object,
) -> None:
    records = [
        _record(
            "TRAIN_LIG",
            "train",
            pdbs=["3ufu"],
            inchikey="IK_TRAIN",
            smiles="CCO",
            seq_hashes=["seq_t"],
        ),
        _record(
            "EVAL_LIG",
            "independent_eval",
            pdbs=["4cx3"],
            inchikey="IK_EVAL",
            smiles="CCN",
            seq_hashes=["seq_e"],
        ),
    ]
    result = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[edge],
    )
    assert result["pass"] is False
    assert result["counts_by_type"]["unresolved_edge_violation"] == 1
    assert result["counts_by_type"]["ligand_ecfp4_tanimoto_overlap"] == 0


# ---------------------------------------------------------------------------
# P0-01d: historical v1 manifest violations, real ECFP4 cache edges, v2 clean
# ---------------------------------------------------------------------------


def test_p0_01d_v1_manifest_detects_historical_violations() -> None:
    manifest = json.loads(V1_MANIFEST.read_text(encoding="utf-8"))
    records = manifest["splits"]
    assert len(records) == 71
    result = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert result["pass"] is False
    counts = result["counts_by_type"]
    assert counts["records_checked"] == 71
    assert counts["splits_present"] == 4
    assert counts["split_pairs_checked"] == 6
    assert counts["pdb_id_overlap"] == 1
    assert counts["ligand_exact_inchikey_overlap"] == 3
    assert counts["sequence_component_overlap"] == 3
    assert counts["records_without_canonical_smiles"] == 71
    assert counts["binding_site_overlap"] == 0
    assert counts["ligand_ecfp4_tanimoto_overlap"] == 0
    assert counts["unresolved_edge_violation"] == 0
    assert counts["record_schema_violation"] == 0
    assert counts["violations_total"] == 7

    pdb_violations = [
        item
        for item in result["violations"]
        if item["type"] == "pdb_id_overlap"
    ]
    assert any(
        item["details"]["pdb_id"] == "3h0a"
        and item["split_a"] == "train"
        and item["split_b"] == "independent_eval"
        for item in pdb_violations
    )

    ik_violations = [
        item
        for item in result["violations"]
        if item["type"] == "ligand_exact_inchikey_overlap"
    ]
    detected_iks = {
        item["details"]["ligand_inchikey"] for item in ik_violations
    }
    assert detected_iks >= {
        "CSFKTRORRCGDRY-XLIONFOSSA-N",
        "ZWYPXJQSZOXLSP-NQIIRXRSSA-N",
        "YNZFFALZMRAPHQ-SYYKKAFVSA-N",
    }
    for item in ik_violations:
        assert item["details"]["group_ids"]
        assert item["details"]["group_ids_by_split"]
        assert item["split_a"] in core.SPLIT_NAMES
        assert item["split_b"] in core.SPLIT_NAMES
        assert core.SPLIT_NAMES.index(item["split_a"]) < (
            core.SPLIT_NAMES.index(item["split_b"])
        )

    seq_violations = [
        item
        for item in result["violations"]
        if item["type"] == "sequence_component_overlap"
    ]
    assert len(seq_violations) == 3
    detected_hashes: set[str] = set()
    for item in seq_violations:
        assert item["split_a"] == "train"
        assert item["split_b"] == "independent_eval"
        assert item["details"]["group_ids_by_split"]["train"]
        assert item["details"]["group_ids_by_split"]["independent_eval"]
        detected_hashes.update(item["details"]["sequence_hashes"])
    assert detected_hashes >= {
        "3e8a7a60df2fda686b05a3c5456a1a69380f20b250c2eb6291acee7fbe504822",
        "bc389b758c19f1d32f942839e8c94698ba1429dad6237bc90f8198b164cff6d2",
        "ea032885773058ac2c1adb9e98b95aa360b089ec83a35113d9152151e5f5e995",
    }

    # Explicit edges derived from the historical component_id grouping must
    # also fail closed with no unresolved endpoints.
    by_component: dict[str, list[str]] = defaultdict(list)
    for record in records:
        by_component[record["component_id"]].append(record["group_id"])
    component_edges = []
    for component_id in sorted(by_component):
        members = sorted(by_component[component_id])
        for other in members[1:]:
            component_edges.append((members[0], other))
    with_component_edges = governance.verify_unified_split_independence(
        records,
        sequence_edges=component_edges,
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert with_component_edges["pass"] is False
    assert (
        with_component_edges["counts_by_type"]["sequence_component_overlap"]
        >= 1
    )
    assert (
        with_component_edges["counts_by_type"]["unresolved_edge_violation"]
        == 0
    )


def test_p0_01d_v1_real_cross_split_ecfp4_edges_detected() -> None:
    if not CANDIDATE_DEDUPED_PATH.is_file():
        pytest.skip("cached candidate_deduped.json fingerprints unavailable")
    manifest = json.loads(V1_MANIFEST.read_text(encoding="utf-8"))
    cache = json.loads(CANDIDATE_DEDUPED_PATH.read_text(encoding="utf-8"))
    fp_by_group = {
        group["group_id"]: int(group["ligand_morgan_ecfp4_hex"], 16)
        for group in cache.get("groups", [])
        if group.get("ligand_morgan_ecfp4_hex")
    }
    records = manifest["splits"]
    fingerprints = {
        record["group_id"]: fp_by_group[record["group_id"]]
        for record in records
        if record["group_id"] in fp_by_group
    }
    assert len(fingerprints) == len(records)
    edges = []
    for idx, left in enumerate(records):
        for right in records[idx + 1 :]:
            if left["split"] == right["split"]:
                continue
            left_fp = fingerprints[left["group_id"]]
            right_fp = fingerprints[right["group_id"]]
            union = (left_fp | right_fp).bit_count()
            if not union:
                continue
            tanimoto = (left_fp & right_fp).bit_count() / union
            if tanimoto >= 0.85:
                edges.append(
                    {
                        "source": left["group_id"],
                        "target": right["group_id"],
                        "tanimoto": tanimoto,
                    }
                )
    assert len(edges) >= 1
    result = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=edges,
    )
    assert result["pass"] is False
    assert (
        result["counts_by_type"]["ligand_ecfp4_tanimoto_overlap"]
        == len(edges)
    )
    tanimoto_violations = [
        item
        for item in result["violations"]
        if item["type"] == "ligand_ecfp4_tanimoto_overlap"
    ]
    for item in tanimoto_violations:
        assert item["details"]["tanimoto"] >= 0.85
        assert item["split_a"] != item["split_b"]
        assert item["details"]["group_ids"]


def _as_edge_list(value: object) -> list:
    if value is None:
        return []
    if isinstance(value, dict):
        for key in ("edges", "items"):
            nested = value.get(key)
            if isinstance(nested, list):
                return nested
        if "source" in value and "target" in value:
            return [value]
        if all(isinstance(item, dict) for item in value.values()):
            return list(value.values())
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def test_p0_01d_v2_manifest_passes_with_zero_violations() -> None:
    if not V2_MANIFEST.is_file():
        pytest.skip("v2 unified splits manifest absent pre-merge")
    manifest = json.loads(V2_MANIFEST.read_text(encoding="utf-8"))
    records = manifest.get("splits")
    if not records:
        records = manifest.get("records")
    assert isinstance(records, list) and records
    audit_inputs = manifest.get("audit_edges")
    if not isinstance(audit_inputs, dict):
        audit_inputs = manifest.get("governance_audit_inputs")
    if not isinstance(audit_inputs, dict):
        audit_inputs = {}
    nested_audit = audit_inputs.get("audit_edges")
    if isinstance(nested_audit, dict):
        audit_inputs = nested_audit
    sequence_edges = _as_edge_list(
        audit_inputs.get("sequence_full_chain")
        or audit_inputs.get("sequence")
        or audit_inputs.get("sequence_edges")
    )
    site_edges = _as_edge_list(
        audit_inputs.get("binding_site")
        or audit_inputs.get("site")
        or audit_inputs.get("binding_site_edges")
    )
    tanimoto_edges = _as_edge_list(
        audit_inputs.get("ligand_ecfp4_tanimoto")
        or audit_inputs.get("ecfp4")
        or audit_inputs.get("ligand_tanimoto_edges")
    )
    result = governance.verify_unified_split_independence(
        records,
        sequence_edges=sequence_edges,
        site_edges=site_edges,
        ligand_tanimoto_edges=tanimoto_edges,
    )
    assert result["pass"] is True, result["violations"][:5]
    assert result["violations"] == []
    assert result["counts_by_type"]["violations_total"] == 0
    for key in VIOLATION_COUNT_KEYS:
        assert result["counts_by_type"][key] == 0
    assert result["counts_by_type"]["records_checked"] == len(records)


def test_p0_01d_synthetic_binding_site_overlap_across_splits() -> None:
    shared_site_records = [
        _record(
            "TRAIN_SITE",
            "train",
            pdbs=["3ufu"],
            inchikey="IK_TRAIN",
            smiles="CCO",
            seq_hashes=["seq_train"],
            site_hashes=["site_shared"],
        ),
        _record(
            "EVAL_SITE",
            "independent_eval",
            pdbs=["4cx3"],
            inchikey="IK_EVAL",
            smiles="CCN",
            seq_hashes=["seq_eval"],
            site_hashes=["site_shared"],
        ),
    ]
    shared = governance.verify_unified_split_independence(
        shared_site_records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert shared["pass"] is False
    assert shared["counts_by_type"]["binding_site_overlap"] == 1
    assert shared["counts_by_type"]["sequence_component_overlap"] == 0
    violation = [
        item
        for item in shared["violations"]
        if item["type"] == "binding_site_overlap"
    ][0]
    assert violation["split_a"] == "train"
    assert violation["split_b"] == "independent_eval"
    assert "site_shared" in violation["details"][
        "binding_site_sequence_hashes"
    ]

    edge_records = [
        _record(
            "TRAIN_SITE",
            "train",
            pdbs=["3ufu"],
            inchikey="IK_TRAIN",
            smiles="CCO",
            seq_hashes=["seq_train"],
            site_hashes=["site_train_only"],
        ),
        _record(
            "EVAL_SITE",
            "independent_eval",
            pdbs=["4cx3"],
            inchikey="IK_EVAL",
            smiles="CCN",
            seq_hashes=["seq_eval_only"],
        ),
    ]
    edge_result = governance.verify_unified_split_independence(
        edge_records,
        sequence_edges=[],
        site_edges=[("site_train_only", "seq_eval_only")],
        ligand_tanimoto_edges=[],
    )
    assert edge_result["pass"] is False
    assert edge_result["counts_by_type"]["binding_site_overlap"] == 1
    assert edge_result["counts_by_type"]["unresolved_edge_violation"] == 0

    unresolved = governance.verify_unified_split_independence(
        edge_records,
        sequence_edges=[],
        site_edges=[("site_train_only", "missing_site_node")],
        ligand_tanimoto_edges=[],
    )
    assert unresolved["pass"] is False
    assert unresolved["counts_by_type"]["binding_site_overlap"] == 0
    assert unresolved["counts_by_type"]["unresolved_edge_violation"] == 1


# ---------------------------------------------------------------------------
# P0-02: dynamic fail-closed G4 promotion gate
# ---------------------------------------------------------------------------


def test_p0_02_g4_gate_dynamic_pass_sanity() -> None:
    inputs = _base_g4_inputs()
    result = governance.evaluate_g4_promotion_gate(**inputs)
    assert result["gate"] == "G4_TIER_A_STRICT"
    assert result["verdict"] == "PASS"
    assert result["G4_TIER_A_STRICT"] == "PASS"
    assert result["G4_TIER_A_STRICT_PASS"] is True
    assert result["passed"] is True
    assert result["failed_checks"] == []
    assert result["blocking_reasons"] == []
    assert set(result["checks"]) == G4_CHECK_NAMES
    assert all(result["checks"].values())
    assert result["binding_site_coverage_status"] == "VERIFIED_3D_COMPLETE"
    assert result["tier_a_eval_counts"] == {"Kd": 250, "Ki": 250}
    assert result["max_tier_a_eval_count"] == 250
    assert result["min_eval_n"] == 200
    assert result["unified_split_violations_count"] == 0
    assert result["claim_flags"] == ALL_FALSE


@pytest.mark.parametrize(
    ("label", "updates", "expected_code"),
    [
        (
            "license_cleared_false",
            {"license_result": {"cleared": False, "rejected_leaked": 0}},
            "license_not_cleared",
        ),
        (
            "license_cleared_truthy_int",
            {"license_result": {"cleared": 1, "rejected_leaked": 0}},
            "license_not_cleared",
        ),
        (
            "license_missing_cleared",
            {"license_result": {"rejected_leaked": 0}},
            "license_not_cleared",
        ),
        (
            "license_none",
            {"license_result": None},
            "license_not_cleared",
        ),
        (
            "rejected_leaked_one",
            {"license_result": {"cleared": True, "rejected_leaked": 1}},
            "license_rejected_leaked_nonzero",
        ),
        (
            "rejected_leaked_bool_true",
            {
                "license_result": {
                    "cleared": True,
                    "rejected_leaked": True,
                }
            },
            "license_rejected_leaked_nonzero",
        ),
        (
            "rejected_leaked_bool_false",
            {
                "license_result": {
                    "cleared": True,
                    "rejected_leaked": False,
                }
            },
            "license_rejected_leaked_nonzero",
        ),
        (
            "rejected_leaked_float_zero",
            {
                "license_result": {
                    "cleared": True,
                    "rejected_leaked": 0.0,
                }
            },
            "license_rejected_leaked_nonzero",
        ),
        (
            "rejected_leaked_missing",
            {"license_result": {"cleared": True}},
            "license_rejected_leaked_nonzero",
        ),
        (
            "mmseqs_ok_false",
            {"mmseqs_attestation": {"ok": False}},
            "mmseqs_attestation_not_ok",
        ),
        (
            "mmseqs_ok_missing",
            {"mmseqs_attestation": {}},
            "mmseqs_attestation_not_ok",
        ),
        (
            "mmseqs_none",
            {"mmseqs_attestation": None},
            "mmseqs_attestation_not_ok",
        ),
        (
            "leakage_executed_false",
            {
                "leakage_audit_result": {
                    "executed": False,
                    "retained_violations": 0,
                }
            },
            "leakage_audit_not_executed",
        ),
        (
            "leakage_none",
            {"leakage_audit_result": None},
            "leakage_audit_not_executed",
        ),
        (
            "retained_violations_one",
            {
                "leakage_audit_result": {
                    "executed": True,
                    "retained_violations": 1,
                }
            },
            "retained_leakage_nonzero",
        ),
        (
            "retained_violations_bool_false",
            {
                "leakage_audit_result": {
                    "executed": True,
                    "retained_violations": False,
                }
            },
            "retained_leakage_nonzero",
        ),
        (
            "retained_violations_missing",
            {"leakage_audit_result": {"executed": True}},
            "retained_leakage_nonzero",
        ),
        (
            "unified_pass_false",
            {"unified_split_audit": {"pass": False, "violations": []}},
            "unified_split_audit_not_pass",
        ),
        (
            "unified_pass_truthy_int",
            {"unified_split_audit": {"pass": 1, "violations": []}},
            "unified_split_audit_not_pass",
        ),
        (
            "unified_violations_present",
            {
                "unified_split_audit": {
                    "pass": True,
                    "violations": [{"type": "pdb_id_overlap"}],
                }
            },
            "unified_split_violations_present",
        ),
        (
            "unified_violations_not_list",
            {
                "unified_split_audit": {
                    "pass": True,
                    "violations": {},
                }
            },
            "unified_split_violations_present",
        ),
        (
            "unified_none",
            {"unified_split_audit": None},
            "unified_split_audit_not_pass",
        ),
        (
            "binding_partial",
            {
                "binding_site_coverage_status": (
                    "PARTIAL_3D_SITE_UNVERIFIED"
                )
            },
            "binding_site_coverage_not_verified_3d_complete",
        ),
        (
            "binding_unknown",
            {"binding_site_coverage_status": "UNKNOWN"},
            "binding_site_coverage_not_verified_3d_complete",
        ),
        (
            "binding_missing",
            {"binding_site_coverage_status": None},
            "binding_site_coverage_not_verified_3d_complete",
        ),
        (
            "binding_wrong_case",
            {"binding_site_coverage_status": "verified_3d_complete"},
            "binding_site_coverage_not_verified_3d_complete",
        ),
        (
            "counts_below_min",
            {"tier_a_eval_counts": {"Kd": 199, "Ki": 199}},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "counts_empty",
            {"tier_a_eval_counts": {}},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "counts_none",
            {"tier_a_eval_counts": None},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "counts_bool_masquerade",
            {"tier_a_eval_counts": {"Kd": True, "Ki": 250}},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "counts_bool_false_masquerade",
            {"tier_a_eval_counts": {"Kd": False, "Ki": 250}},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "counts_negative",
            {"tier_a_eval_counts": {"Kd": -1, "Ki": 250}},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "counts_non_str_key",
            {"tier_a_eval_counts": {1: 250, "Ki": 250}},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "counts_string_value",
            {"tier_a_eval_counts": {"Kd": "250", "Ki": 250}},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "counts_float_value",
            {"tier_a_eval_counts": {"Kd": 250.0, "Ki": 250}},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "min_eval_n_too_high",
            {"min_eval_n": 251},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "min_eval_n_bool_true",
            {"min_eval_n": True},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "min_eval_n_negative",
            {"min_eval_n": -1},
            "tier_a_eval_min_n_not_met",
        ),
        (
            "min_eval_n_string",
            {"min_eval_n": "200"},
            "tier_a_eval_min_n_not_met",
        ),
    ],
)
def test_p0_02_g4_gate_single_toggle_blocks(
    label: str,
    updates: dict,
    expected_code: str,
) -> None:
    inputs = _base_g4_inputs()
    inputs.update(updates)
    result = governance.evaluate_g4_promotion_gate(**inputs)
    assert result["gate"] == "G4_TIER_A_STRICT"
    assert result["verdict"] == "BLOCKED", label
    assert result["G4_TIER_A_STRICT"] != "PASS"
    assert result["G4_TIER_A_STRICT"] == "BLOCKED"
    assert result["G4_TIER_A_STRICT_PASS"] is False
    assert result["passed"] is False
    assert result["failed_checks"], label
    assert expected_code in result["failed_checks"], (
        label,
        result["failed_checks"],
    )
    assert set(result["failed_checks"]) <= G4_FAILED_CODES
    assert len(result["blocking_reasons"]) == len(result["failed_checks"])
    assert set(result["checks"]) == G4_CHECK_NAMES
    assert result["claim_flags"] == ALL_FALSE


def test_p0_02_g4_gate_malformed_inputs_fail_closed_without_raising() -> None:
    result = governance.evaluate_g4_promotion_gate(
        license_result=None,
        mmseqs_attestation=[],
        leakage_audit_result={},
        unified_split_audit="bad",
        binding_site_coverage_status=None,
        tier_a_eval_counts=[],
        min_eval_n=None,
    )
    assert result["verdict"] == "BLOCKED"
    assert result["G4_TIER_A_STRICT_PASS"] is False
    assert set(result["failed_checks"]) == G4_FAILED_CODES
    assert result["failed_checks"] == [
        "license_not_cleared",
        "license_rejected_leaked_nonzero",
        "mmseqs_attestation_not_ok",
        "leakage_audit_not_executed",
        "retained_leakage_nonzero",
        "unified_split_audit_not_pass",
        "unified_split_violations_present",
        "binding_site_coverage_not_verified_3d_complete",
        "tier_a_eval_assays_invalid",
        "min_eval_n_below_official_floor",
        "tier_a_eval_unique_groups_inconsistent",
        "tier_a_eval_min_n_not_met",
    ]
    assert result["tier_a_eval_counts"] == {}
    assert result["max_tier_a_eval_count"] is None
    assert result["unified_split_violations_count"] is None
    assert result["binding_site_coverage_status"] is None
    assert isinstance(result["min_eval_n"], int)
    assert result["claim_flags"] == ALL_FALSE

    for bad_inputs in (
        {
            "license_result": [],
            "mmseqs_attestation": None,
            "leakage_audit_result": [],
            "unified_split_audit": {"pass": True},
            "binding_site_coverage_status": "UNKNOWN",
            "tier_a_eval_counts": {"Kd": 250},
            "min_eval_n": 100,
        },
        {
            "license_result": {"cleared": True, "rejected_leaked": 0},
            "mmseqs_attestation": {"ok": True},
            "leakage_audit_result": {
                "executed": True,
                "retained_violations": 0,
            },
            "unified_split_audit": {
                "pass": True,
                "violations": [],
            },
            "binding_site_coverage_status": "VERIFIED_3D_COMPLETE",
            "tier_a_eval_counts": {"Kd": 250, 7: 250},
            "min_eval_n": 100,
        },
    ):
        res = governance.evaluate_g4_promotion_gate(**bad_inputs)
        assert res["verdict"] == "BLOCKED"
        assert res["G4_TIER_A_STRICT_PASS"] is False
        assert res["failed_checks"]
        assert set(res["checks"]) == G4_CHECK_NAMES


# ---------------------------------------------------------------------------
# P0-03: gap-inflated alignment + missing spans + invalid spans
# ---------------------------------------------------------------------------


def test_p0_03_gap_inflated_alignment_rejected_by_span_predicate() -> None:
    # Legacy align-12 layout: query,target,fident,alnlen,qlen,tlen,
    # qstart,qend,tstart,tend,evalue,bits
    line = "qA\ttA\t0.90\t85\t100\t100\t1\t75\t1\t75\t1e-50\t150"
    hits = core.parse_mmseqs_rows([line])
    assert len(hits) == 1
    hit = hits[0]
    assert hit["fident"] == pytest.approx(0.90)
    assert hit["alnlen"] == 85
    assert hit["qlen"] == 100
    assert hit["tlen"] == 100
    assert hit["has_span"] is True
    assert hit["span_valid"] is True
    assert hit["query_aligned_span"] == 75
    assert hit["target_aligned_span"] == 75
    assert hit["query_span_coverage"] == pytest.approx(0.75)
    assert hit["target_span_coverage"] == pytest.approx(0.75)
    assert hit["alnlen_ratio"] == pytest.approx(0.85)
    assert hit["alnlen_query_ratio"] == pytest.approx(0.85)
    assert hit["alnlen_target_ratio"] == pytest.approx(0.85)
    assert hit["coverage_basis"] == "span"
    assert core.is_full_chain_hit(hit, min_fident=0.30, min_cov=0.80) is False
    assert core.is_legacy_alnlen_full_chain_hit(
        hit, min_fident=0.30, min_cov=0.80
    ) is True
    assert core.is_local_hit(hit) is True

    boundary_line = (
        "qB\ttB\t0.90\t80\t100\t100\t1\t80\t1\t80\t1e-40\t120"
    )
    boundary_hit = core.parse_mmseqs_rows([boundary_line])[0]
    assert boundary_hit["query_span_coverage"] == pytest.approx(0.80)
    assert core.is_full_chain_hit(boundary_hit) is True


def test_p0_03_missing_spans_fail_closed() -> None:
    # Legacy length-only 7-column G6 layout: no span columns.
    line = "qG\ttG\t0.90\t85\t100\t100\t1e-50"
    hits = core.parse_mmseqs_rows([line])
    assert len(hits) == 1
    hit = hits[0]
    assert hit["has_span"] is False
    assert hit["has_lengths"] is True
    assert hit["span_valid"] is False
    assert hit["qstart"] is None
    assert hit["qend"] is None
    assert hit["tstart"] is None
    assert hit["tend"] is None
    assert hit["query_span_coverage"] is None
    assert hit["target_span_coverage"] is None
    assert hit["coverage_basis"] == "unavailable_missing_span"
    assert hit["alnlen_ratio"] == pytest.approx(0.85)
    assert core.is_full_chain_hit(hit) is False
    assert core.is_legacy_alnlen_full_chain_hit(hit) is True
    assert core.is_local_hit(hit) is True


@pytest.mark.parametrize(
    "call",
    [
        lambda: core.aligned_span(0, 10),
        lambda: core.aligned_span(1, 0),
        lambda: core.aligned_span(-1, 10),
        lambda: core.aligned_span(1, -5),
        lambda: core.aligned_span(True, 10),
        lambda: core.aligned_span(1, False),
        lambda: core.aligned_span(1, 101, 100),
        lambda: core.aligned_span(1, 10, 0),
        lambda: core.aligned_span(1, 10, -1),
        lambda: core.span_coverage(1, 10, 0),
        lambda: core.span_coverage(1, 10, -5),
        lambda: core.span_coverage(1, 100, 50),
        lambda: core.parse_mmseqs_rows(
            ["q\tt\t0.9\t85\t0\t0\t0\t75\t0\t75\t1e-50\t150\t100\t100"],
            columns=core.CANONICAL_COLUMNS,
        ),
    ],
)
def test_p0_03_invalid_spans_raise_alignment_span_error(call) -> None:
    with pytest.raises(core.AlignmentSpanError):
        call()


# ---------------------------------------------------------------------------
# P1-01: G4/G6 core re-exports are identical function objects/outputs
# ---------------------------------------------------------------------------


def _assert_module_reexports_core(module) -> None:
    for symbol in CORE_REEXPORT_SYMBOLS:
        assert hasattr(module, symbol), f"{module.__name__} missing {symbol}"
        assert getattr(module, symbol) is getattr(core, symbol), (
            f"{module.__name__}.{symbol} is not the shared core function"
        )


def test_p1_01_g4_module_reexports_core_symbols() -> None:
    module = _import_updated_module(
        G4_MODULE_PATH, "step11_g4_bindingdb_pipeline"
    )
    _assert_module_reexports_core(module)


def test_p1_01_g6_builder_reexports_core_symbols() -> None:
    module = _import_updated_module(
        G6_BUILDER_PATH, "step11_g6_sealed_r5_builder"
    )
    _assert_module_reexports_core(module)


def test_p1_01_g6_pipeline_reexports_core_symbols() -> None:
    module = _import_updated_module(
        G6_PIPELINE_PATH, "step11_g6_sealed_r5_pipeline"
    )
    _assert_module_reexports_core(module)


def _coverage_summary(module, hits: list[dict]) -> list[dict]:
    return [
        {
            "query": hit["query"],
            "target": hit["target"],
            "query_aligned_span": hit["query_aligned_span"],
            "target_aligned_span": hit["target_aligned_span"],
            "query_span_coverage": hit["query_span_coverage"],
            "target_span_coverage": hit["target_span_coverage"],
            "coverage_basis": hit["coverage_basis"],
            "is_full_chain_hit": module.is_full_chain_hit(hit),
            "is_local_hit": module.is_local_hit(hit),
        }
        for hit in hits
    ]


def test_p1_01_g4_and_g6_identical_coverage_cluster_outputs(
    tmp_path: Path,
) -> None:
    if not _has_core_reference(G4_MODULE_PATH):
        pytest.skip("G4 module old/absent in pre-merge worktree")
    w3_paths = [
        path
        for path in (G6_BUILDER_PATH, G6_PIPELINE_PATH)
        if _has_core_reference(path)
    ]
    if not w3_paths:
        pytest.skip("updated G6 modules absent in pre-merge worktree")

    modules = [importlib.import_module("step11_g4_bindingdb_pipeline")]
    if _has_core_reference(G6_BUILDER_PATH):
        modules.append(
            importlib.import_module("step11_g6_sealed_r5_builder")
        )
    if _has_core_reference(G6_PIPELINE_PATH):
        modules.append(
            importlib.import_module("step11_g6_sealed_r5_pipeline")
        )
    for module in modules:
        _assert_module_reexports_core(module)

    lines = [
        "qA\ttA\t0.90\t85\t100\t100\t1\t75\t1\t75\t1e-50\t150",
        "qB\ttB\t0.95\t90\t100\t100\t1\t90\t1\t90\t1e-60\t200",
        "qC\ttC\t0.80\t70\t100\t100\t1\t70\t1\t70\t1e-30\t100",
    ]
    m8_path = tmp_path / "search.m8"
    m8_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    core_rows = core.parse_mmseqs_rows(lines)
    core_file_rows = core.parse_mmseqs_file(m8_path)
    assert core_rows == core_file_rows
    nodes = sorted(
        {
            endpoint
            for hit in core_rows
            for endpoint in (hit["query"], hit["target"])
        }
    )
    full_chain_edges = [
        (hit["query"], hit["target"])
        for hit in core_rows
        if core.is_full_chain_hit(hit)
    ]
    typed_edges = [
        {
            "edge_type": "sequence_full_chain",
            "source": source,
            "target": target,
            "fident": 0.95,
        }
        for source, target in full_chain_edges
    ]
    core_components = core.build_connected_components(
        nodes, full_chain_edges
    )
    core_multimodal = core.build_multimodal_components(nodes, typed_edges)

    for module in modules:
        rows = module.parse_mmseqs_rows(lines)
        file_rows = module.parse_mmseqs_file(m8_path)
        assert rows == core_rows
        assert file_rows == core_rows
        assert _coverage_summary(module, rows) == _coverage_summary(
            core, core_rows
        )
        components = module.build_connected_components(
            nodes, full_chain_edges
        )
        multimodal = module.build_multimodal_components(nodes, typed_edges)
        assert components == core_components
        assert multimodal == core_multimodal
        assert module.aligned_span(1, 75, 100) == core.aligned_span(
            1, 75, 100
        )
        assert module.span_coverage(1, 75, 100) == core.span_coverage(
            1, 75, 100
        )


# ---------------------------------------------------------------------------
# P1-03: G6 summarize_g6_counts_from_raw recomputes dynamically
# ---------------------------------------------------------------------------


def _lookup_count(counts: object, token: str) -> int | None:
    if not isinstance(counts, dict):
        return None
    candidates = (
        token,
        token.lower(),
        token.upper(),
        f"struct_{token.lower()}",
        f"status_{token.lower()}",
        f"{token.lower()}_count",
    )
    for candidate in candidates:
        if candidate in counts:
            value = counts[candidate]
            if isinstance(value, int) and not isinstance(value, bool):
                return value
    for value in counts.values():
        if isinstance(value, dict):
            nested = _lookup_count(value, token)
            if nested is not None:
                return nested
    return None


def _flatten_int_values(value: object) -> list[int]:
    found: list[int] = []
    if isinstance(value, dict):
        for item in value.values():
            found.extend(_flatten_int_values(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            found.extend(_flatten_int_values(item))
    elif isinstance(value, int) and not isinstance(value, bool):
        found.append(value)
    return found


def test_p1_03_g6_counts_recompute_dynamically_from_raw_inputs() -> None:
    if not _has_core_reference(G6_PIPELINE_PATH):
        pytest.skip(
            "updated G6 pipeline module absent in pre-merge worktree"
        )
    pipeline = importlib.import_module("step11_g6_sealed_r5_pipeline")
    summarize = getattr(pipeline, "summarize_g6_counts_from_raw", None)
    assert callable(summarize), (
        "pipeline must expose summarize_g6_counts_from_raw(*, ...)"
    )

    structural_a = [
        {"status": "pass"},
        {"status": "pass"},
        {"status": "pass"},
        {"status": "reject", "reason": "ligand_instance_not_one"},
        {"status": "reject", "reason": "occupancy_not_one"},
    ]
    pb_a = [
        {"status": "pass"},
        {"status": "pass"},
        {"status": "pass"},
        {"status": "pass"},
        {"status": "reject", "reason": "rdkit_sanitize_failed"},
    ]
    nodes_a = ["cand_a", "cand_b", "cand_c", "cand_d"]
    candidates_a = [{"pdb_id": node} for node in nodes_a]
    edges_a = [("cand_a", "cand_b")]

    structural_b = (
        [{"status": "pass"} for _ in range(7)]
        + [
            {
                "status": "reject",
                "reason": "ligand_instance_not_one",
            },
            {
                "status": "reject",
                "reason": "ligand_instance_not_one",
            },
            {"status": "reject", "reason": "covalent_struct_conn"},
            {"status": "reject", "reason": "covalent_struct_conn"},
            {"status": "reject", "reason": "altloc_present"},
        ]
    )
    pb_b = (
        [{"status": "pass"} for _ in range(11)]
        + [
            {"status": "reject", "reason": "pb_failed"},
            {"status": "reject", "reason": "pb_failed"},
            {"status": "reject", "reason": "template_atom_mismatch"},
        ]
    )
    nodes_b = ["n1", "n2", "n3", "n4", "n5", "n6", "n7"]
    candidates_b = [{"pdb_id": node} for node in nodes_b]
    edges_b = [("n1", "n2"), ("n2", "n3"), ("n5", "n6")]

    result_a = summarize(
        structural_filter_entries=structural_a,
        pb_entries=pb_a,
        query_candidates=candidates_a,
        self_edges=edges_a,
        node_ids=nodes_a,
    )
    result_b = summarize(
        structural_filter_entries=structural_b,
        pb_entries=pb_b,
        query_candidates=candidates_b,
        self_edges=edges_b,
        node_ids=nodes_b,
    )
    required_keys = {
        "structural_filter_counts",
        "posebusters_counts",
        "n_query_candidates",
        "self_cluster_count",
        "largest_cluster",
    }
    assert required_keys <= set(result_a)
    assert required_keys <= set(result_b)
    assert result_a["n_query_candidates"] == 4
    assert result_b["n_query_candidates"] == 7

    expected_components_a = core.build_connected_components(
        nodes_a, edges_a
    )
    expected_components_b = core.build_connected_components(
        nodes_b, edges_b
    )
    assert result_a["self_cluster_count"] == (
        expected_components_a["component_count"]
    )
    assert result_b["self_cluster_count"] == (
        expected_components_b["component_count"]
    )
    assert result_a["largest_cluster"] == max(
        len(member) for member in expected_components_a["components"]
    )
    assert result_b["largest_cluster"] == max(
        len(member) for member in expected_components_b["components"]
    )

    expected_structural_a = {
        "pass": 3,
        "reject": 2,
        "ligand_instance_not_one": 1,
        "occupancy_not_one": 1,
    }
    expected_structural_b = {
        "pass": 7,
        "reject": 5,
        "ligand_instance_not_one": 2,
        "covalent_struct_conn": 2,
        "altloc_present": 1,
    }
    expected_pb_a = {
        "pass": 4,
        "reject": 1,
        "rdkit_sanitize_failed": 1,
    }
    expected_pb_b = {
        "pass": 11,
        "reject": 3,
        "pb_failed": 2,
        "template_atom_mismatch": 1,
    }
    for token, expected in expected_structural_a.items():
        assert (
            _lookup_count(result_a["structural_filter_counts"], token)
            == expected
        )
    for token, expected in expected_structural_b.items():
        assert (
            _lookup_count(result_b["structural_filter_counts"], token)
            == expected
        )
    for token, expected in expected_pb_a.items():
        assert _lookup_count(result_a["posebusters_counts"], token) == (
            expected
        )
    for token, expected in expected_pb_b.items():
        assert _lookup_count(result_b["posebusters_counts"], token) == (
            expected
        )

    assert (
        result_a["structural_filter_counts"]
        != result_b["structural_filter_counts"]
    )
    assert result_a["posebusters_counts"] != result_b["posebusters_counts"]
    assert result_a["self_cluster_count"] != result_b["self_cluster_count"]
    assert result_a["largest_cluster"] != result_b["largest_cluster"]

    old_literals = {58, 603, 772, 837}
    for result in (result_a, result_b):
        for key in (
            "n_query_candidates",
            "self_cluster_count",
            "largest_cluster",
        ):
            assert result[key] not in old_literals
        flattened = _flatten_int_values(
            result["structural_filter_counts"]
        ) + _flatten_int_values(result["posebusters_counts"])
        assert not (set(flattened) & old_literals)


# ---------------------------------------------------------------------------
# P1-04: fail-closed G6 evidence integrity
# ---------------------------------------------------------------------------


def _base_g6_evidence() -> dict:
    return {
        "status": "BLOCKED",
        "vault": {"locked_v1_exists": False},
        "runs": {key: 0 for key in REQUIRED_RUN_KEYS},
        "claim_flags": dict(ALL_FALSE),
    }


def test_p1_04_g6_missing_runs_reports_unknown_not_zero() -> None:
    evidence = _base_g6_evidence()
    del evidence["runs"]
    result = governance.evaluate_g6_evidence_integrity(evidence)
    assert result["runs"] == {
        key: "UNKNOWN" for key in REQUIRED_RUN_KEYS
    }
    for key in REQUIRED_RUN_KEYS:
        assert result["runs"][key] == "UNKNOWN"
        assert isinstance(result["runs"][key], str)
        assert result["runs"][key] != 0
    assert result["missing_runs_keys"] == sorted(REQUIRED_RUN_KEYS)
    assert result["runs_verified"] is False
    assert result["status"] == "BLOCKED"
    assert result["blocked"] is True
    assert result["integrity_ok"] is False
    assert result["ok"] is False
    assert "runs" in result["missing_fields"]
    assert result["locked_v1_exists"] is False
    assert result["lock_state"] == "LOCK1_NOT_SEALED_BLOCKED"
    assert result["claim_flags_all_false"] is True
    assert result["missing_fields"] == ["runs"]
    for flag in REQUIRED_CLAIM_FLAGS:
        assert result[flag] is False

    partial = _base_g6_evidence()
    partial["runs"] = {"docking_runs_executed": 0}
    partial_result = governance.evaluate_g6_evidence_integrity(partial)
    assert partial_result["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": "UNKNOWN",
        "rmsd_evaluations_executed": "UNKNOWN",
    }
    assert partial_result["missing_runs_keys"] == sorted(
        [
            "model_inferences_executed",
            "rmsd_evaluations_executed",
        ]
    )
    assert partial_result["runs_verified"] is False
    assert partial_result["status"] == "BLOCKED"


@pytest.mark.parametrize(
    ("claim_flags", "expected_missing", "expected_invalid"),
    [
        ({}, sorted(REQUIRED_CLAIM_FLAGS), []),
        (
            {
                "claim_safe": False,
                "calibrated": False,
                "scientifically_validated": False,
                "scientific_validity_green": False,
            },
            ["product_qualified"],
            [],
        ),
        (
            {**ALL_FALSE, "claim_safe": True},
            [],
            ["claim_safe"],
        ),
        (
            {**ALL_FALSE, "calibrated": 0},
            [],
            ["calibrated"],
        ),
        (
            {**ALL_FALSE, "scientifically_validated": "false"},
            [],
            ["scientifically_validated"],
        ),
        (
            {**ALL_FALSE, "scientific_validity_green": None},
            [],
            ["scientific_validity_green"],
        ),
        (
            {**ALL_FALSE, "product_qualified": True},
            [],
            ["product_qualified"],
        ),
    ],
)
def test_p1_04_g6_claim_flags_fail_closed(
    claim_flags: dict,
    expected_missing: list[str],
    expected_invalid: list[str],
) -> None:
    evidence = _base_g6_evidence()
    evidence["claim_flags"] = claim_flags
    result = governance.evaluate_g6_evidence_integrity(evidence)
    assert result["claim_flags"] == claim_flags
    assert result["claim_flags_all_false"] is False
    assert result["claim_flags_missing_keys"] == expected_missing
    assert result["claim_flags_invalid_keys"] == expected_invalid
    assert result["status"] == "BLOCKED"
    assert result["blocked"] is True
    assert result["integrity_ok"] is False
    assert result["ok"] is False
    for flag in REQUIRED_CLAIM_FLAGS:
        assert result[flag] is False


def test_p1_04_g6_missing_top_level_fields_and_non_mapping() -> None:
    empty = governance.evaluate_g6_evidence_integrity({})
    assert empty["missing_fields"] == [
        "claim_flags",
        "runs",
        "status",
        "vault",
    ]
    assert empty["status"] == "BLOCKED"
    assert empty["blocked"] is True
    assert empty["ok"] is False
    assert empty["integrity_ok"] is False
    assert empty["runs"] == {
        key: "UNKNOWN" for key in REQUIRED_RUN_KEYS
    }
    assert empty["missing_runs_keys"] == sorted(REQUIRED_RUN_KEYS)
    assert empty["runs_verified"] is False
    assert empty["claim_flags"] == {}
    assert empty["claim_flags_all_false"] is False
    assert empty["claim_flags_missing_keys"] == sorted(
        REQUIRED_CLAIM_FLAGS
    )
    assert empty["claim_flags_invalid_keys"] == []
    assert empty["locked_v1_exists"] is False
    assert empty["lock_state"] == "LOCK1_NOT_SEALED_BLOCKED"
    for flag in REQUIRED_CLAIM_FLAGS:
        assert empty[flag] is False

    for field in ("status", "vault", "runs", "claim_flags"):
        evidence = _base_g6_evidence()
        del evidence[field]
        result = governance.evaluate_g6_evidence_integrity(evidence)
        assert field in result["missing_fields"]
        assert result["status"] == "BLOCKED"
        assert result["integrity_ok"] is False
        assert result["ok"] is False

        none_evidence = _base_g6_evidence()
        none_evidence[field] = None
        none_result = governance.evaluate_g6_evidence_integrity(
            none_evidence
        )
        assert field in none_result["missing_fields"]
        assert none_result["status"] == "BLOCKED"
        assert none_result["integrity_ok"] is False

    for non_mapping in (None, [], "BLOCKED", 0):
        result = governance.evaluate_g6_evidence_integrity(non_mapping)
        assert result["missing_fields"] == [
            "claim_flags",
            "runs",
            "status",
            "vault",
        ]
        assert result["status"] == "BLOCKED"
        assert result["blocked"] is True
        assert result["integrity_ok"] is False
        for flag in REQUIRED_CLAIM_FLAGS:
            assert result[flag] is False


@pytest.mark.parametrize(
    ("run_value", "expected_runs_value", "expected_issue"),
    [
        (1, 1, "nonzero_run_value:docking_runs_executed"),
        (-1, "UNKNOWN", "invalid_run_value:docking_runs_executed"),
        (False, "UNKNOWN", "invalid_run_value:docking_runs_executed"),
        (True, "UNKNOWN", "invalid_run_value:docking_runs_executed"),
        ("0", "UNKNOWN", "invalid_run_value:docking_runs_executed"),
        (0.0, "UNKNOWN", "invalid_run_value:docking_runs_executed"),
        (None, "UNKNOWN", "invalid_run_value:docking_runs_executed"),
    ],
)
def test_p1_04_g6_run_values_strict_int_zero_only(
    run_value: object,
    expected_runs_value: object,
    expected_issue: str,
) -> None:
    evidence = _base_g6_evidence()
    evidence["runs"]["docking_runs_executed"] = run_value
    result = governance.evaluate_g6_evidence_integrity(evidence)
    assert result["runs"]["docking_runs_executed"] == (
        expected_runs_value
    )
    if isinstance(expected_runs_value, str):
        assert isinstance(
            result["runs"]["docking_runs_executed"], str
        )
    assert result["runs_verified"] is False
    assert result["status"] == "BLOCKED"
    assert result["integrity_ok"] is False
    assert result["missing_runs_keys"] == []
    assert expected_issue in result["issues"]


def test_p1_04_g6_real_stage1_w3_evidence() -> None:
    evidence = json.loads(W3_EVIDENCE.read_text(encoding="utf-8"))
    result = governance.evaluate_g6_evidence_integrity(evidence)
    assert result["ok"] is True
    assert result["integrity_ok"] is True
    assert result["status"] == "BLOCKED"
    assert result["blocked"] is True
    assert result["lock_state"] == "LOCK1_NOT_SEALED_BLOCKED"
    assert result["locked_v1_exists"] is False
    assert result["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    assert result["missing_runs_keys"] == []
    assert result["runs_verified"] is True
    assert result["claim_flags_all_false"] is True
    assert result["claim_flags_missing_keys"] == []
    assert result["claim_flags_invalid_keys"] == []
    assert result["missing_fields"] == []
    assert result["issues"] == []
    assert result["claim_flags"] == ALL_FALSE
    for flag in REQUIRED_CLAIM_FLAGS:
        assert result[flag] is False


def test_p1_04_g6_sealed_only_when_integrity_status_and_lock_all_true() -> None:
    # Conflicting top-level locked_v1_exists=True vs vault.locked_v1_exists=False
    # and missing lock_state/manifest/vault verification MUST fail closed (P0-02).
    conflicting = _base_g6_evidence()
    conflicting["status"] = "SEALED"
    conflicting["locked_v1_exists"] = True
    conflict_res = governance.evaluate_g6_evidence_integrity(conflicting)
    assert conflict_res["integrity_ok"] is False
    assert conflict_res["status"] == "BLOCKED"
    assert conflict_res["blocked"] is True
    assert "locked_v1_exists_conflict" in conflict_res["issues"]

    # Fully verified SEALED + LOCK1_UNTOUCHED + matching 64-hex SHA + structured vault_verification -> SEALED.
    verified_sealed = _base_g6_evidence()
    verified_sealed["status"] = "SEALED"
    verified_sealed["lock_state"] = "LOCK1_UNTOUCHED"
    verified_sealed["vault"] = {
        "locked_v1_exists": True,
        "sealed_r5_manifest_sha256": "b" * 64,
        "vault_dir": "/tmp/mock_locked_v1",
    }
    result = governance.evaluate_g6_evidence_integrity(
        verified_sealed,
        vault_verification=_structured_vault_verification("b" * 64, "/tmp/mock_locked_v1"),
    )
    assert result["integrity_ok"] is True
    assert result["status"] == "SEALED"
    assert result["blocked"] is False
    assert result["locked_v1_exists"] is True
    assert result["lock_state"] == "LOCK1_UNTOUCHED"
    assert result["vault_verified"] is True

    blocked_evidence = _base_g6_evidence()
    blocked_evidence["vault"] = {"locked_v1_exists": True}
    blocked_result = governance.evaluate_g6_evidence_integrity(
        blocked_evidence
    )
    assert blocked_result["status"] == "BLOCKED"
    assert blocked_result["blocked"] is True

    # Without lock_state=LOCK1_UNTOUCHED and vault verification, SEALED fails closed.
    vault_derived = _base_g6_evidence()
    vault_derived["status"] = "SEALED"
    vault_derived["vault"] = {"locked_v1_exists": True}
    vault_result = governance.evaluate_g6_evidence_integrity(vault_derived)
    assert vault_result["locked_v1_exists"] is True
    assert vault_result["status"] == "BLOCKED"
    assert vault_result["blocked"] is True

    missing_lock = _base_g6_evidence()
    missing_lock["status"] = "SEALED"
    missing_lock["vault"] = {}
    missing_lock_result = governance.evaluate_g6_evidence_integrity(
        missing_lock
    )
    assert missing_lock_result["locked_v1_exists"] is False
    assert missing_lock_result["status"] == "BLOCKED"


def test_p1_04_g6_builder_summarize_blocked_status_agrees() -> None:
    if not _has_core_reference(G6_BUILDER_PATH):
        pytest.skip(
            "updated G6 builder absent in pre-merge worktree; equivalence "
            "assertion runs on merged main"
        )
    builder = _import_updated_module(
        G6_BUILDER_PATH, "step11_g6_sealed_r5_builder"
    )
    summarize = getattr(builder, "summarize_blocked_status", None)
    assert callable(summarize), (
        "builder must expose summarize_blocked_status(evidence)"
    )
    required_builder_keys = {
        "status",
        "blocked",
        "runs",
        "missing_runs_keys",
        "runs_verified",
        "claim_flags",
        "claim_flags_all_false",
        "claim_flags_missing_keys",
        "claim_flags_invalid_keys",
        "missing_fields",
        "locked_v1_exists",
        "lock_state",
        "integrity_ok",
        *REQUIRED_CLAIM_FLAGS,
    }
    compare_keys = required_builder_keys - {
        *REQUIRED_CLAIM_FLAGS,
        "claim_flags",
    }

    missing_runs = _base_g6_evidence()
    del missing_runs["runs"]
    empty_claims = _base_g6_evidence()
    empty_claims["claim_flags"] = {}
    invalid_claims = _base_g6_evidence()
    invalid_claims["claim_flags"] = {
        **ALL_FALSE,
        "calibrated": True,
    }
    missing_fields = {
        "status": "BLOCKED",
        "runs": {key: 0 for key in REQUIRED_RUN_KEYS},
        "claim_flags": dict(ALL_FALSE),
    }
    real_evidence = json.loads(W3_EVIDENCE.read_text(encoding="utf-8"))
    for evidence in (
        missing_runs,
        empty_claims,
        invalid_claims,
        missing_fields,
        real_evidence,
    ):
        builder_result = summarize(evidence)
        governance_result = governance.evaluate_g6_evidence_integrity(
            evidence
        )
        assert required_builder_keys <= set(builder_result)
        assert isinstance(builder_result["claim_flags"], dict)
        for key in compare_keys:
            assert builder_result[key] == governance_result[key], (
                key,
                builder_result.get(key),
                governance_result.get(key),
            )
        for flag in REQUIRED_CLAIM_FLAGS:
            assert builder_result[flag] is False


# ---------------------------------------------------------------------------
# Pure stdlib / zero-Torch / zero-RDKit probe for governance + core
# ---------------------------------------------------------------------------


def test_governance_and_core_pure_stdlib_zero_torch_zero_rdkit() -> None:
    code = r"""
import ast
import sys

sys.modules["torch"] = None
sys.modules["rdkit"] = None
sys.path.insert(0, sys.argv[1])

import step11_sequence_alignment_core as core
import step11_data_governance as gov

assert sys.modules.get("torch") is None
assert sys.modules.get("rdkit") is None
assert core.__name__ == "step11_sequence_alignment_core"

records = [
    {
        "group_id": "g1",
        "split": "train",
        "verified_pdb_ids": ["3ufu"],
        "ligand_inchikey": "IK1",
        "target_sequence_hashes": ["h1"],
        "ligand_canonical_smiles": "CCO",
    },
    {
        "group_id": "g2",
        "split": "independent_eval",
        "verified_pdb_ids": ["4cx3"],
        "ligand_inchikey": "IK2",
        "target_sequence_hashes": ["h2"],
        "ligand_canonical_smiles": "CCN",
    },
]
audit = gov.verify_unified_split_independence(
    records,
    sequence_edges=[],
    site_edges=[],
    ligand_tanimoto_edges=[],
)
assert audit["pass"] is True
gate_mismatch = gov.evaluate_g4_promotion_gate(
    license_result={"cleared": True, "rejected_leaked": 0},
    mmseqs_attestation={"ok": True},
    leakage_audit_result={"executed": True, "retained_violations": 0},
    unified_split_audit=audit,
    binding_site_coverage_status="VERIFIED_3D_COMPLETE",
    tier_a_eval_counts={"Kd": 250, "Ki": 250},
)
assert gate_mismatch["G4_TIER_A_STRICT"] == "BLOCKED"
assert "tier_a_eval_unique_groups_inconsistent" in gate_mismatch["failed_checks"]
gate = gov.evaluate_g4_promotion_gate(
    license_result={"cleared": True, "rejected_leaked": 0},
    mmseqs_attestation={"ok": True},
    leakage_audit_result={"executed": True, "retained_violations": 0},
    unified_split_audit={
        "pass": True,
        "violations": [],
        "unique_group_count": 500,
        "records_match_unique_groups": True,
        "unique_tier_a_eval_counts": {"Kd": 250, "Ki": 250},
        "records_split_digest_sha256": "1" * 64,
        "records_content_digest_sha256": "2" * 64,
        "audit_inputs_digest_sha256": "3" * 64,
        "audit_protocol_digest_sha256": gov.G4_OFFICIAL_AUDIT_PROTOCOL_DIGEST_SHA256,
    },
    binding_site_coverage_status="VERIFIED_3D_COMPLETE",
    tier_a_eval_counts={"Kd": 250, "Ki": 250},
)
assert gate["G4_TIER_A_STRICT"] == "PASS"
g6 = gov.evaluate_g6_evidence_integrity(
    {"status": "BLOCKED", "vault": {}, "runs": {}, "claim_flags": {}}
)
assert g6["status"] == "BLOCKED"
assert sys.modules.get("torch") is None
assert sys.modules.get("rdkit") is None

allowed = {
    "__future__",
    "hashlib",
    "json",
    "math",
    "re",
    "stat",
    "itertools",
    "pathlib",
    "typing",
    "sys",
    "importlib",
    "step11_sequence_alignment_core",
}
for path in (core.__file__, gov.__file__):
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in allowed, alias.name
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module:
                assert module.split(".")[0] in allowed, module
print("OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", code, str(BENCH_DIR)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(ROOT),
        },
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "OK"


def test_p0_01c_end_to_end_g4_gate_rejects_tanimoto_overlap() -> None:
    records = [
        _record(
            "TRAIN_LIG",
            "train",
            pdbs=["3ufu"],
            inchikey="IK_TRAIN",
            smiles="CCO",
            seq_hashes=["seq_t"],
        ),
        _record(
            "EVAL_LIG",
            "independent_eval",
            pdbs=["4cx3"],
            inchikey="IK_EVAL",
            smiles="CCN",
            seq_hashes=["seq_e"],
        ),
    ]
    audit = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[
            {"source": "TRAIN_LIG", "target": "EVAL_LIG", "tanimoto": 0.90}
        ],
    )
    assert audit["pass"] is False
    assert audit["counts_by_type"]["ligand_ecfp4_tanimoto_overlap"] == 1
    assert math.isclose(audit["violations"][0]["details"]["tanimoto"], 0.90)
    gate_inputs = _base_g4_inputs()
    gate_inputs["unified_split_audit"] = audit
    gate = governance.evaluate_g4_promotion_gate(**gate_inputs)
    assert gate["verdict"] == "BLOCKED"
    assert gate["G4_TIER_A_STRICT_PASS"] is False


# ---------------------------------------------------------------------------
# Stage 1.2 Adversarial Re-Review Counterexample Suite (P0-01..P0-04, P1-01..P1-02)
# ---------------------------------------------------------------------------


def test_stage1_2_p0_01_g4_rejects_ic50_ec50_and_zero_min_eval_n() -> None:
    """P0-01: IC50/EC50/arbitrary assays and min_eval_n < 200 MUST fail closed."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    base = _base_g4_inputs()

    # Counterexample 1: IC50=200 must be BLOCKED (both governance and pipeline).
    for bad_counts in (
        {"IC50": 200},
        {"EC50": 250},
        {"Kd": 250, "IC50": 10},
        {"arbitrary": 500},
    ):
        inp = {**base, "tier_a_eval_counts": bad_counts}
        gov_res = governance.evaluate_g4_promotion_gate(**inp)
        pip_res = g4p.evaluate_g4_gate(**inp)
        assert gov_res["verdict"] == "BLOCKED", bad_counts
        assert "tier_a_eval_assays_invalid" in gov_res["failed_checks"]
        assert pip_res == gov_res

    # Counterexample 2: Kd=0/Ki=0 with min_eval_n=0 must be BLOCKED.
    for low_floor in (0, 1, 50, 199):
        inp = {
            **base,
            "tier_a_eval_counts": {"Kd": 0, "Ki": 0},
            "min_eval_n": low_floor,
        }
        gov_res = governance.evaluate_g4_promotion_gate(**inp)
        pip_res = g4p.evaluate_g4_gate(**inp)
        assert gov_res["verdict"] == "BLOCKED", low_floor
        assert "min_eval_n_below_official_floor" in gov_res["failed_checks"]
        assert pip_res == gov_res

    # Counterexample 3: Kd=200/Ki=0 with floor=200 + matching audit & records -> PASS;
    # mismatched records OR missing unique-group evidence OR mixed-dataset audit+records -> BLOCKED.
    synthetic_200 = [
        _record(
            f"G_{i:03d}",
            "independent_eval",
            tier="Tier-A_Strict",
            assay_type="Kd",
        )
        for i in range(200)
    ]
    synthetic_200_audit = governance.verify_unified_split_independence(
        synthetic_200,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert synthetic_200_audit["pass"] is True
    assert synthetic_200_audit["records_split_digest_sha256"]

    # 3a: Bare audit without unique-group evidence + no records MUST be BLOCKED (Stage 1.2.1 P0-01).
    no_evidence_res = governance.evaluate_g4_promotion_gate(
        **{
            **base,
            "unified_split_audit": {"pass": True, "violations": []},
            "tier_a_eval_counts": {"Kd": 200, "Ki": 0},
            "min_eval_n": 200,
        }
    )
    assert no_evidence_res["verdict"] == "BLOCKED"
    assert "tier_a_eval_unique_groups_inconsistent" in no_evidence_res["failed_checks"]

    # 3b: Mixed-dataset attack (real 71-group audit + synthetic 200-group records) MUST be BLOCKED!
    v2_manifest = json.loads(
        (
            ROOT
            / "benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_unified_splits_v2.json"
        ).read_text(encoding="utf-8")
    )
    real_71_audit = governance.verify_unified_split_independence(
        **g4p.build_unified_split_governance_inputs_v2(v2_manifest)
    )
    assert real_71_audit["pass"] is True
    mixed_attack = governance.evaluate_g4_promotion_gate(
        **{
            **base,
            "unified_split_audit": real_71_audit,
            "tier_a_eval_counts": {"Kd": 200, "Ki": 0},
            "min_eval_n": 200,
            "records": synthetic_200,
        }
    )
    assert mixed_attack["verdict"] == "BLOCKED"
    assert "tier_a_eval_unique_groups_inconsistent" in mixed_attack["failed_checks"]

    # 3c: Genuine matching audit + records -> PASS.
    good_res = governance.evaluate_g4_promotion_gate(
        **{
            **base,
            "unified_split_audit": synthetic_200_audit,
            "tier_a_eval_counts": {"Kd": 200, "Ki": 0},
            "min_eval_n": 200,
            "records": synthetic_200,
        }
    )
    assert good_res["verdict"] == "PASS"
    assert good_res["recomputed_unique_tier_a_eval_counts"] == {"Kd": 200, "Ki": 0}

    inflated_res = governance.evaluate_g4_promotion_gate(
        **{
            **base,
            "unified_split_audit": synthetic_200_audit,
            "tier_a_eval_counts": {"Kd": 201, "Ki": 0},
            "min_eval_n": 200,
            "records": synthetic_200,
        }
    )
    assert inflated_res["verdict"] == "BLOCKED"
    assert "tier_a_eval_unique_groups_inconsistent" in inflated_res["failed_checks"]

    # Diagnostic sensitivity helper is explicitly non-official.
    diag_base = {k: v for k, v in base.items() if k != "min_eval_n"}
    diag_base["unified_split_audit"] = {
        **base["unified_split_audit"],
        "unique_group_count": 60,
        "unique_tier_a_eval_counts": {"Kd": 50, "Ki": 10},
    }
    diag = governance.diagnose_g4_gate_sensitivity(
        **{
            **diag_base,
            "tier_a_eval_counts": {"Kd": 50, "Ki": 10},
            "diagnostic_min_eval_n": 50,
        }
    )
    assert diag["diagnostic_only"] is True
    assert diag["official_promotion_authorized"] is False
    assert diag["official_verdict"] == "BLOCKED"
    assert diag["would_meet_diagnostic_floor"] is True


def test_stage1_2_p0_02_g6_unknown_fail_and_conflicting_vault_always_blocked() -> None:
    """P0-02: UNKNOWN/FAIL/empty/conflicting lock_state or vault -> BLOCKED in BOTH functions."""
    g6b = _import_updated_module(G6_BUILDER_PATH, "step11_g6_sealed_r5_builder")
    base = _base_g6_evidence()

    counterexamples = [
        {
            **base,
            "status": "UNKNOWN",
            "vault": {"locked_v1_exists": True},
            "lock_state": "LOCK1_NOT_SEALED_BLOCKED",
        },
        {
            **base,
            "status": "FAIL",
            "locked_v1_exists": True,
            "vault": {"locked_v1_exists": False},
        },
        {
            **base,
            "status": "",
            "locked_v1_exists": True,
            "vault": {"locked_v1_exists": False},
        },
        {
            **base,
            "status": "SEALED",
            "vault": {"locked_v1_exists": True},
            "lock_state": "LOCK1_NOT_SEALED_BLOCKED",
        },
        {
            **base,
            "status": "SEALED",
            "lock_state": "LOCK1_UNTOUCHED",
            "vault": {"locked_v1_exists": True},
            # missing manifest sha256 and physical vault verification
        },
    ]
    for ev in counterexamples:
        gov_res = governance.evaluate_g6_evidence_integrity(ev)
        bld_res = g6b.summarize_blocked_status(ev)
        assert gov_res["status"] == "BLOCKED", ev
        assert gov_res["blocked"] is True
        assert bld_res == gov_res

    # Additional P0-02 Stage 1.2.1 counterexamples:
    # 1) Standalone boolean vault_verified=True MUST be BLOCKED.
    bool_only_ev = {
        **base,
        "status": "SEALED",
        "lock_state": "LOCK1_UNTOUCHED",
        "vault_verified": True,
        "vault": {
            "locked_v1_exists": True,
            "sealed_r5_manifest_sha256": "a" * 64,
            "vault_dir": "/tmp/mock_locked_v1",
        },
    }
    assert governance.evaluate_g6_evidence_integrity(bool_only_ev)["status"] == "BLOCKED"
    assert g6b.summarize_blocked_status(bool_only_ev)["status"] == "BLOCKED"

    # 2) Bare vault_verification={"ok": True} without structured fields MUST be BLOCKED.
    assert (
        governance.evaluate_g6_evidence_integrity(
            bool_only_ev, vault_verification={"ok": True}
        )["status"]
        == "BLOCKED"
    )

    # 3) Manifest SHA mismatch between evidence ("a"*64) and vault_verification ("b"*64) MUST be BLOCKED.
    sha_mismatch = governance.evaluate_g6_evidence_integrity(
        bool_only_ev,
        vault_verification=_structured_vault_verification("b" * 64, "/tmp/mock_locked_v1"),
    )
    assert sha_mismatch["status"] == "BLOCKED"
    assert "vault_verification_manifest_sha256_mismatch" in sha_mismatch["issues"]

    # 4) Vault dir path mismatch MUST be BLOCKED.
    path_mismatch = governance.evaluate_g6_evidence_integrity(
        bool_only_ev,
        vault_verification=_structured_vault_verification("a" * 64, "/tmp/other_vault"),
    )
    assert path_mismatch["status"] == "BLOCKED"
    assert "vault_verification_path_mismatch" in path_mismatch["issues"]

    # Positive control: SEALED only when ALL integrity + lock_state + matching SHA + structured vault_verification hold.
    valid_sealed = {
        **base,
        "status": "SEALED",
        "lock_state": "LOCK1_UNTOUCHED",
        "vault": {
            "locked_v1_exists": True,
            "sealed_r5_manifest_sha256": "c" * 64,
            "vault_dir": "/tmp/mock_locked_v1",
        },
    }
    vv_ok = _structured_vault_verification("c" * 64, "/tmp/mock_locked_v1")
    gov_ok = governance.evaluate_g6_evidence_integrity(
        valid_sealed, vault_verification=vv_ok
    )
    bld_ok = g6b.summarize_blocked_status(
        valid_sealed, vault_verification=vv_ok
    )
    assert gov_ok["status"] == "SEALED"
    assert gov_ok["blocked"] is False
    assert gov_ok == bld_ok


def test_stage1_2_p0_03_split_validator_rejects_duplicates_and_empty_records() -> None:
    """P0-03: Duplicated 142 rows and empty 0 rows MUST FAIL."""
    v2_manifest_path = (
        ROOT
        / "benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_unified_splits_v2.json"
    )
    v2_manifest = json.loads(v2_manifest_path.read_text(encoding="utf-8"))
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    inputs = g4p.build_unified_split_governance_inputs_v2(v2_manifest)

    # P0-04 direct **inputs splat must work with zero TypeError!
    clean = governance.verify_unified_split_independence(**inputs)
    assert clean["pass"] is True
    assert clean["violations"] == []
    assert clean["unique_group_count"] == 71
    assert clean["records_match_unique_groups"] is True

    # Duplicated 71 * 2 = 142 rows MUST fail with duplicate_group_id == 71.
    dup_inputs = {**inputs, "records": list(inputs["records"]) + list(inputs["records"])}
    dup = governance.verify_unified_split_independence(**dup_inputs)
    assert dup["pass"] is False
    assert dup["counts_by_type"]["duplicate_group_id"] == 71
    assert dup["records_match_unique_groups"] is False

    # Empty 0 rows + 0 edges MUST fail with empty_records_prohibited == 1.
    empty = governance.verify_unified_split_independence(
        [],
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert empty["pass"] is False
    assert empty["counts_by_type"]["empty_records_prohibited"] == 1

    # Missing/extra expected_group_ids MUST fail closed.
    missing_exp = governance.verify_unified_split_independence(
        **inputs,
        expected_group_ids={r["group_id"] for r in inputs["records"]} | {"EXTRA_GROUP"},
    )
    assert missing_exp["pass"] is False
    assert missing_exp["counts_by_type"]["expected_group_id_mismatch"] == 1


def test_stage1_2_p1_01_and_p1_02_live_audit_evidence_and_orthogonal_lini() -> None:
    """P1-01 & P1-02: Verify G4 span re-audit invariance and G6 orthogonal LINI classification."""
    g6p = _import_updated_module(
        BENCH_DIR / "step11_g6_sealed_r5_pipeline.py",
        "step11_g6_sealed_r5_pipeline",
    )
    # Unit test: symmetric homodimer WITH co-occurring ZN + EDO must STILL report symmetric geometry!
    sample_rec = {
        "pdb_id": "9ZZZ",
        "ccd": "LIG",
        "found": 2,
        "n_chosen": 2,
        "chosen": [
            {
                "chain": "A",
                "chain_sequence_sha256": "seq_hash_same",
                "contact_signature": ["ASP:10", "HIS:20", "TRP:30"],
            },
            {
                "chain": "B",
                "chain_sequence_sha256": "seq_hash_same",
                "contact_signature": ["ASP:10", "HIS:20", "TRP:30"],
            },
        ],
        "other_nonpoly": {"ZN": 2, "EDO": 4},
    }
    classified = g6p.classify_lini_record(sample_rec)
    assert classified["meets_symmetric_homomultimer_geometry"] is True
    assert classified["legacy_priority_subtype"] == "multi_ligand_heterogeneous_nonpolymer"
    assert classified["other_nonpoly_categories"]["has_metal_ion"] is True
    assert classified["other_nonpoly_categories"]["has_solvent_or_buffer"] is True
    assert classified["orthogonal_attributes"]["meets_symmetric_homomultimer_geometry"] is True

    # Evidence checks (generated by live Stage 1.2 audits).
    span_ev_path = (
        ROOT
        / "benchmarks/docking_search_v2/evidence/step11_stage1_2_g4_prior_span_reaudit.json"
    )
    span_ev = json.loads(span_ev_path.read_text(encoding="utf-8"))
    assert span_ev["legacy_alnlen_full_chain_hits"] == 531
    assert span_ev["span_full_chain_hits"] == 517
    assert span_ev["hit_delta_span_minus_legacy"] == -14
    assert span_ev["clean_denominator_invariant_71"] is True
    assert all(v is False for v in span_ev["claim_flags"].values())

    orth_ev_path = (
        ROOT
        / "benchmarks/docking_search_v2/evidence/step11_stage1_2_g6_orthogonal_lini_audit.json"
    )
    orth_ev = json.loads(orth_ev_path.read_text(encoding="utf-8"))
    assert orth_ev["total_entries"] == 1012
    assert orth_ev["symmetric_without_other_nonpoly_count"] == 128
    assert orth_ev["symmetric_with_other_nonpoly_count"] == 529
    assert orth_ev["total_symmetric_homomultimer_geometry_count"] == 657
    assert orth_ev["non_symmetric_count"] == 355
    assert orth_ev["additional_symmetric_evaluation_status"]["posebusters_check_status"] == "UNKNOWN_SEPARATE_SCOPE"
    assert orth_ev["additional_symmetric_evaluation_status"]["leakage_check_status"] == "UNKNOWN_SEPARATE_SCOPE"
    assert orth_ev["additional_symmetric_evaluation_status"]["sealed_r5_150_achievability"] == "UNKNOWN"
    assert all(v is False for v in orth_ev["claim_flags"].values())
    # Stage 1.2.1 P1-01/P1-02: exact 2x4 cross-tabulation & non-overlapping candidate pools.
    prox = orth_ev["additional_symmetric_3d_proximity_to_ligand"]
    assert prox["proximity_scope"] == "pooled_chosen_ligand_heavy_atoms_not_per_pocket"
    assert prox["mutually_exclusive_5A_buckets"] == {
        "no_other_nonpoly_within_5A": 229,
        "only_solvent_or_buffer_within_5A": 84,
        "solvent_or_buffer_and_other_within_5A": 68,
        "only_non_solvent_other_within_5A": 148,
    }
    assert prox["whole_structure_vs_5A_cross_tab"] == {
        "whole_structure_solvent_or_buffer_only": {
            "no_other_nonpoly_within_5A": 100,
            "only_solvent_or_buffer_within_5A": 52,
            "solvent_or_buffer_and_other_within_5A": 0,
            "only_non_solvent_other_within_5A": 0,
        },
        "whole_structure_has_non_solvent_nonpoly": {
            "no_other_nonpoly_within_5A": 129,
            "only_solvent_or_buffer_within_5A": 32,
            "solvent_or_buffer_and_other_within_5A": 68,
            "only_non_solvent_other_within_5A": 148,
        },
    }
    assert prox["unique_candidate_pools"] == {
        "no_other_nonpoly_within_5A": 229,
        "no_other_nonpoly_within_5A_union_whole_structure_solvent_only": 281,
        "no_other_nonpoly_within_5A_plus_only_solvent_within_5A": 313,
    }


def test_stage1_2_1_p1_03_g4_reaudit_handles_list_group_flags_on_span_delta(tmp_path: Path) -> None:
    """P1-03: reaudit_g4_vs_prior_span_coverage must handle list group_flags when legacy != span."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    # Construct 12-column legacy_align m8 where alnlen/len >= 0.80 (gap-inflated)
    # but aligned_span/len < 0.80 for both cseq_S1 and cseq_S2.
    m8 = tmp_path / "synthetic.m8"
    m8.write_text(
        "\n".join(
            [
                # query target fident alnlen qlen tlen qstart qend tstart tend evalue bits
                "cseq_S1\tprior_1\t0.50\t85\t100\t100\t1\t70\t1\t70\t1e-10\t100",
                "cseq_S2\tprior_2\t0.50\t85\t100\t100\t1\t70\t1\t70\t1e-10\t100",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    dedup = tmp_path / "dedup.json"
    dedup.write_text(
        json.dumps(
            {
                "groups": [
                    {"group_id": "G_ONLY_FULL", "target_sequence_hashes": ["S1"]},
                    {"group_id": "G_MULTI_REASON", "target_sequence_hashes": ["S2"]},
                ]
            }
        ),
        encoding="utf-8",
    )
    # Real leakage_final.json stores group_flags[gid] as list[str], NOT dict!
    leak = tmp_path / "leak.json"
    leak.write_text(
        json.dumps(
            {
                "final_clean_group_count": 0,
                "group_flags": {
                    "G_ONLY_FULL": ["full_chain_identity_ge_0.30"],
                    "G_MULTI_REASON": [
                        "full_chain_identity_ge_0.30",
                        "ligand_exact_inchikey_prior_overlap",
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    res = g4p.reaudit_g4_vs_prior_span_coverage(
        m8_path=m8, leakage_final_path=leak, dedup_path=dedup
    )
    assert res["legacy_alnlen_full_chain_hits"] == 2
    assert res["span_full_chain_hits"] == 0
    assert res["groups_only_legacy_full_chain"] == ["G_MULTI_REASON", "G_ONLY_FULL"]
    assert res["groups_becoming_clean_under_span"] == ["G_ONLY_FULL"]
    assert res["clean_group_count_span"] == 1


def test_stage1_2_2_p0_01_mutating_ligand_or_sequence_under_same_group_id_blocks() -> None:
    """Stage 1.2.2 P0-01: Mutating InChIKey/SMILES/sequence under same group_id MUST invalidate old audit."""
    base = _base_g4_inputs()
    records = [
        _record(
            "G_TRAIN",
            "train",
            pdbs=["1AAA"],
            inchikey="IK_TRAIN_UNIQUE",
            smiles="CCO",
            seq_hashes=["seq_train_unique"],
            tier="Tier-A_Strict",
            assay_type="Kd",
        )
    ] + [
        _record(
            f"G_EVAL_{i:03d}",
            "independent_eval",
            pdbs=[f"2E{i:02d}"],
            inchikey=f"IK_EVAL_{i:03d}",
            smiles=f"C{'C' * (i % 12)}N{i}",
            seq_hashes=[f"seq_eval_{i:03d}"],
            tier="Tier-A_Strict",
            assay_type="Kd",
        )
        for i in range(200)
    ]
    initial_audit = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert initial_audit["pass"] is True
    assert initial_audit["records_content_digest_sha256"]
    assert initial_audit["audit_inputs_digest_sha256"]
    assert initial_audit["audit_protocol_digest_sha256"]

    # Baseline PASS with matching records and audit.
    ok_gate = governance.evaluate_g4_promotion_gate(
        **{
            **base,
            "unified_split_audit": initial_audit,
            "tier_a_eval_counts": {"Kd": 200, "Ki": 0},
            "min_eval_n": 200,
            "records": records,
        }
    )
    assert ok_gate["verdict"] == "PASS"

    # Counterexample A: Mutate eval ligand InChIKey & SMILES to match train while keeping same group_id/split!
    mutated_ligand = [dict(r) for r in records]
    mutated_ligand[1] = {
        **mutated_ligand[1],
        "ligand_inchikey": "IK_TRAIN_UNIQUE",
        "ligand_canonical_smiles": "CCO",
    }
    lig_gate = governance.evaluate_g4_promotion_gate(
        **{
            **base,
            "unified_split_audit": initial_audit,
            "tier_a_eval_counts": {"Kd": 200, "Ki": 0},
            "min_eval_n": 200,
            "records": mutated_ligand,
        }
    )
    assert lig_gate["verdict"] == "BLOCKED"
    assert "tier_a_eval_unique_groups_inconsistent" in lig_gate["failed_checks"]

    # Counterexample B: Mutate eval target_sequence_hashes while keeping same group_id/split!
    mutated_seq = [dict(r) for r in records]
    mutated_seq[1] = {
        **mutated_seq[1],
        "target_sequence_hashes": ["seq_train_unique"],
    }
    seq_gate = governance.evaluate_g4_promotion_gate(
        **{
            **base,
            "unified_split_audit": initial_audit,
            "tier_a_eval_counts": {"Kd": 200, "Ki": 0},
            "min_eval_n": 200,
            "records": mutated_seq,
        }
    )
    assert seq_gate["verdict"] == "BLOCKED"
    assert "tier_a_eval_unique_groups_inconsistent" in seq_gate["failed_checks"]


def test_stage1_2_2_p0_02_g6_sha_conflict_and_missing_manifest_path_blocked() -> None:
    """Stage 1.2.2 P0-02: Conflicting top/vault SHAs and missing manifest_path MUST fail closed."""
    g6b = _import_updated_module(G6_BUILDER_PATH, "step11_g6_sealed_r5_builder")
    base = _base_g6_evidence()

    # Counterexample A: top-level SHA == b*64, nested vault SHA == c*64, vv SHA == b*64 -> BLOCKED!
    conflicting_shas = {
        **base,
        "status": "SEALED",
        "lock_state": "LOCK1_UNTOUCHED",
        "sealed_r5_manifest_sha256": "b" * 64,
        "vault": {
            "locked_v1_exists": True,
            "sealed_r5_manifest_sha256": "c" * 64,
            "vault_dir": "/tmp/mock_locked_v1",
        },
    }
    vv_b = _structured_vault_verification("b" * 64, "/tmp/mock_locked_v1")
    gov_conflict = governance.evaluate_g6_evidence_integrity(
        conflicting_shas, vault_verification=vv_b
    )
    bld_conflict = g6b.summarize_blocked_status(
        conflicting_shas, vault_verification=vv_b
    )
    assert gov_conflict["status"] == "BLOCKED"
    assert "sealed_manifest_sha256_conflict" in gov_conflict["issues"]
    assert bld_conflict == gov_conflict

    # Counterexample B: evidence declares manifest_path, vault_verification omits manifest_path -> BLOCKED!
    declared_mpath = {
        **base,
        "status": "SEALED",
        "lock_state": "LOCK1_UNTOUCHED",
        "manifest_path": "/tmp/mock_locked_v1/manifest.json",
        "vault": {
            "locked_v1_exists": True,
            "sealed_r5_manifest_sha256": "b" * 64,
            "vault_dir": "/tmp/mock_locked_v1",
        },
    }
    vv_no_mpath = {k: v for k, v in vv_b.items() if k != "manifest_path"}
    gov_missing_mp = governance.evaluate_g6_evidence_integrity(
        declared_mpath, vault_verification=vv_no_mpath
    )
    bld_missing_mp = g6b.summarize_blocked_status(
        declared_mpath, vault_verification=vv_no_mpath
    )
    assert gov_missing_mp["status"] == "BLOCKED"
    assert "vault_verification_manifest_path_missing" in gov_missing_mp["issues"]
    assert bld_missing_mp == gov_missing_mp


# ---------------------------------------------------------------------------
# PR #653 Codex Review Regression Tests (P1-1..P1-3, P2-1..P2-3)
# ---------------------------------------------------------------------------


def test_pr653_codex_p1_1_relaxed_tanimoto_protocol_digest_blocked() -> None:
    """P1-1: Auditing with relaxed min_tanimoto=1.0 MUST be blocked by official promotion gate."""
    base = _base_g4_inputs()
    records = [
        _record(
            "G_TRAIN",
            "train",
            pdbs=["1AAA"],
            inchikey="IK_TRAIN_U",
            smiles="CCO",
            seq_hashes=["seq_t"],
            tier="Tier-A_Strict",
            assay_type="Kd",
        )
    ] + [
        _record(
            f"G_EV_{i:03d}",
            "independent_eval",
            pdbs=[f"2E{i:02d}"],
            inchikey=f"IK_EV_{i:03d}",
            smiles=f"C{'C' * (i % 10)}N{i}",
            seq_hashes=[f"seq_ev_{i:03d}"],
            tier="Tier-A_Strict",
            assay_type="Kd",
        )
        for i in range(200)
    ]
    edges = [{"source": "G_TRAIN", "target": "G_EV_000", "tanimoto": 0.90}]
    relaxed_audit = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=edges,
        min_tanimoto=1.0,
    )
    assert relaxed_audit["pass"] is True
    assert (
        relaxed_audit["audit_protocol_digest_sha256"]
        != governance.G4_OFFICIAL_AUDIT_PROTOCOL_DIGEST_SHA256
    )
    gate_relaxed = governance.evaluate_g4_promotion_gate(
        **{
            **base,
            "unified_split_audit": relaxed_audit,
            "tier_a_eval_counts": {"Kd": 200, "Ki": 0},
            "min_eval_n": 200,
            "records": records,
        }
    )
    assert gate_relaxed["verdict"] == "BLOCKED"
    assert "tier_a_eval_unique_groups_inconsistent" in gate_relaxed["failed_checks"]


def test_pr653_codex_p1_3_gapped_qaln_taln_contact_identity_and_mmseqs_flag() -> None:
    """P1-3: run_mmseqs_search requests qaln,taln and _alignment_contact_identity handles gaps & rejects unequal lengths."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    src = Path(g4p.__file__).read_text(encoding="utf-8")
    assert '",qaln,taln"' in src
    assert '",qseq,tseq"' not in src

    # Gapped alignment starting at qstart=2: query residues at 0-based indices [1, 2, 3]
    # align against identical target residues across a query gap.
    hit_gapped = {
        "qstart": 2,
        "qaln": "A-CD",
        "taln": "AXCD",
    }
    assert math.isclose(g4p._alignment_contact_identity(hit_gapped, [1, 2, 3]), 1.0)

    # Unequal-length ungapped strings or mismatched alnlen must fail closed (ValueError, NEVER 0.0!).
    hit_mismatched_len = {
        "qstart": 1,
        "qseq": "ACDEF",
        "tseq": "ACDEFGH",
    }
    with pytest.raises(ValueError, match="mismatched_alignment_lengths"):
        g4p._alignment_contact_identity(hit_mismatched_len, [0, 1])

    hit_mismatched_alnlen = {
        "qstart": 1,
        "alnlen": 10,
        "qaln": "ACDEF",
        "taln": "ACDEF",
    }
    with pytest.raises(ValueError, match="alignment_length_mismatch_vs_alnlen"):
        g4p._alignment_contact_identity(hit_mismatched_alnlen, [0, 1])


def test_pr653_codex_p2_1_binding_site_cache_keyed_by_pdb_and_comp_id() -> None:
    """P2-1: extract_candidate_binding_sites keys ligand contact cache by (pid, comp_id), not pid alone."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    src = Path(g4p.__file__).read_text(encoding="utf-8")
    assert "cif_cache: dict[tuple[str, str], Any] = {}" in src
    assert "if key not in cif_cache:" in src
    assert "parsed = cif_cache[key]" in src


def test_pr653_codex_p2_2_empty_polymer_sequence_rejected_from_symmetry() -> None:
    """P2-2: Ligand-only chains with empty polymer sequence MUST NOT qualify as symmetric_homomultimer."""
    import hashlib

    g6p = _import_updated_module(
        BENCH_DIR / "step11_g6_sealed_r5_pipeline.py",
        "step11_g6_sealed_r5_pipeline",
    )
    empty_sha = hashlib.sha256(b"").hexdigest()
    rec_empty_seq = {
        "pdb_id": "9EMP",
        "ccd": "LIG",
        "found": 2,
        "n_chosen": 2,
        "chosen": [
            {
                "chain": "X",
                "chain_sequence_sha256": empty_sha,
                "chain_sequence_length": 0,
                "contact_signature": [],
            },
            {
                "chain": "Y",
                "chain_sequence_sha256": empty_sha,
                "chain_sequence_length": 0,
                "contact_signature": [],
            },
        ],
        "other_nonpoly": {},
    }
    classified = g6p.classify_lini_record(rec_empty_seq)
    assert classified["identical_entity_sequence"] is False
    assert classified["meets_symmetric_homomultimer_geometry"] is False
    assert classified["subtype"] != "symmetric_homomultimer"


def test_pr653_codex_p2_3_span_cache_rejects_mismatched_digests(tmp_path: Path) -> None:
    """P2-3: ensure_span_mmseqs_artifacts MUST NOT reuse cached span TSVs when input/output SHAs mismatch."""
    g6p = _import_updated_module(
        BENCH_DIR / "step11_g6_sealed_r5_pipeline.py",
        "step11_g6_sealed_r5_pipeline",
    )
    cache_root = tmp_path / "work"
    sub = cache_root / g6p.STEP11_1_SUBDIR
    sub.mkdir(parents=True)
    (cache_root / "mm_self.tsv").write_text("a\tb\t0.5\t10\t10\t10\t1e-5\n", encoding="utf-8")
    (cache_root / "mm_full.tsv").write_text("a\tb\t0.5\t10\t10\t10\t1e-5\n", encoding="utf-8")
    (cache_root / "query_full.fasta").write_text(">q1\nACDEFGHIKLMNPQRSTVWY\n", encoding="utf-8")
    (cache_root / "ref_full.fasta").write_text(">r1\nACDEFGHIKLMNPQRSTVWY\n", encoding="utf-8")
    self_tsv = sub / g6p.SPAN_SELF_FILENAME
    full_tsv = sub / g6p.SPAN_FULL_FILENAME
    self_tsv.write_text("q1\tq1\t1.0\t20\t0\t0\t1\t20\t1\t20\t0\t100\t20\t20\n", encoding="utf-8")
    full_tsv.write_text("q1\tr1\t1.0\t20\t0\t0\t1\t20\t1\t20\t0\t100\t20\t20\n", encoding="utf-8")
    meta = {
        "input_fasta_sha256": {
            "query_full.fasta": g6p.sha256_file(cache_root / "query_full.fasta"),
            "ref_full.fasta": g6p.sha256_file(cache_root / "ref_full.fasta"),
        },
        "self_search": {"output_sha256": g6p.sha256_file(self_tsv)},
        "full_search": {"output_sha256": g6p.sha256_file(full_tsv)},
    }
    meta_path = sub / g6p.SPAN_ARTIFACTS_METADATA_FILENAME
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    # Matching digests -> safe reuse without touching MMseqs2 binary.
    reused = g6p.generate_span_alignment_artifacts(
        cache_root, mmseqs_bin=tmp_path / "nonexistent_mmseqs"
    )
    assert reused["reused_existing_artifacts"] is True

    # Tamper self_tsv -> MUST NOT reuse (attempts regeneration and fails on missing binary).
    self_tsv.write_text("TRUNCATED\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        g6p.generate_span_alignment_artifacts(
            cache_root, mmseqs_bin=tmp_path / "nonexistent_mmseqs"
        )


def test_pr653_codex_p1_2_build_g6_evidence_verifies_physical_vault_before_sealed() -> None:
    """P1-2: build_g6_evidence must invoke verify_sealed_r5_vault_lock1 and evaluate_g6_evidence_integrity."""
    g6p = _import_updated_module(
        BENCH_DIR / "step11_g6_sealed_r5_pipeline.py",
        "step11_g6_sealed_r5_pipeline",
    )
    src = Path(g6p.__file__).read_text(encoding="utf-8")
    assert "verify_sealed_r5_vault_lock1(" in src
    assert "evaluate_g6_evidence_integrity(" in src
    assert '"read_only_lock_created": bool(physical_vault_verified)' in src


def test_pr653_round2_p0_prior_binding_site_unique_pdb_coverage() -> None:
    """Round 2 P0: Two reference rows on PDB A and zero on PDB B MUST NOT certify VERIFIED_3D_COMPLETE."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    res_incomplete = g4p.derive_binding_site_3d_coverage_status(
        candidate_target_sequence_count=10,
        candidate_sequences_with_contact_sets=10,
        clean_target_sequence_count=5,
        clean_sequences_with_contact_sets=5,
        prior_pdb_count=2,
        prior_pdbs_with_local_3d_receptor_and_ligand=2,
        prior_3d_contact_reference_sets_extracted=2,
        prior_3d_contact_extraction_executed=True,
        prior_required_pdb_ids=["1aaa", "2bbb"],
        prior_covered_pdb_ids=["1aaa"],
        prior_duplicate_ref_row_count=1,
    )
    assert res_incomplete["status"] == "PARTIAL_3D_SITE_UNVERIFIED"
    assert res_incomplete["conditions"]["prior_3d_contact_coverage_complete"] is False
    assert res_incomplete["counts"]["prior_unique_pdbs_with_3d_contact_refs"] == 1
    assert res_incomplete["counts"]["prior_missing_3d_contact_pdb_count"] == 1
    assert res_incomplete["counts"]["prior_missing_3d_contact_pdb_ids_sample"] == ["2bbb"]

    res_complete = g4p.derive_binding_site_3d_coverage_status(
        candidate_target_sequence_count=10,
        candidate_sequences_with_contact_sets=10,
        clean_target_sequence_count=5,
        clean_sequences_with_contact_sets=5,
        prior_pdb_count=2,
        prior_pdbs_with_local_3d_receptor_and_ligand=2,
        prior_3d_contact_reference_sets_extracted=3,
        prior_3d_contact_extraction_executed=True,
        prior_required_pdb_ids=["1aaa", "2bbb"],
        prior_covered_pdb_ids=["1aaa", "2bbb"],
        prior_duplicate_ref_row_count=1,
    )
    assert res_complete["status"] == "VERIFIED_3D_COMPLETE"
    assert res_complete["conditions"]["prior_3d_contact_coverage_complete"] is True
    assert res_complete["counts"]["prior_missing_3d_contact_pdb_count"] == 0


def test_pr653_round2_p1_legacy_qseq_cache_not_reused_and_verified_scope_uses_original_hashes(
    tmp_path: Path,
) -> None:
    """Round 2 P1: Legacy qseq,tseq cache is rejected; verified G4 scope retains original BindingDB hashes."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    g4_src = Path(g4p.__file__).read_text(encoding="utf-8")
    assert "prev_fmt == expected_fields" in g4_src
    assert "invalid_gapped_alignment_format" in g4_src

    g6p = _import_updated_module(
        BENCH_DIR / "step11_g6_sealed_r5_pipeline.py",
        "step11_g6_sealed_r5_pipeline",
    )
    # Fixture: confirmed PDB has truncated observed mmCIF sequence hash,
    # while original BindingDB target hash is in candidate_deduped / pool.
    g4_cache = tmp_path / "g4_cache"
    g4_cache.mkdir()
    pool_path = tmp_path / "g4_pool.json"
    pool_path.write_text(
        json.dumps(
            {
                "pdb_ids": ["1abc"],
                "ligand_inchikeys": ["IK1"],
                "ligand_smiles_by_inchikey": {"IK1": "CCO"},
                "chain_sequence_sha256s": ["orig_hash_bindingdb"],
                "chain_sequence_count": 1,
                "qualified_verified_pdb_ids": ["1abc"],
            }
        ),
        encoding="utf-8",
    )
    (g4_cache / "candidate_deduped.json").write_text(
        json.dumps(
            {
                "groups": [
                    {
                        "group_id": "G1",
                        "record_ids": ["R1"],
                        "verified_pdb_ids": ["1abc"],
                        "target_sequence_hashes": ["orig_hash_bindingdb"],
                        "ligand_inchikey": "IK1",
                        "ligand_canonical_smiles": "CCO",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (g4_cache / "leakage_final.json").write_text(
        json.dumps({"final_clean_group_ids": ["G1"]}), encoding="utf-8"
    )
    (g4_cache / "candidate_mmcif_confirmed.json").write_text(
        json.dumps(
            {
                "confirmed_pdb_ids": ["1abc"],
                "confirmed_record_count": 1,
                "records": {"R1": [{"pdb_id": "1abc", "comp_inchikey": "IK1"}]},
                "per_pdb_results": {
                    "1abc": {
                        "cif_chain_polymer_sequences": {
                            "A": {"sha256": "truncated_observed_cif_hash"}
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "prior_cohorts.json").write_text(
        json.dumps({"cohorts": {"G4-BindingDB-pool": {"pdb_ids_lower": ["1abc"]}}}),
        encoding="utf-8",
    )
    fasta_path = tmp_path / "g4.fasta"
    fasta_path.write_text(">orig_hash_bindingdb\nACDEFGHIKLMNPQRSTVWY\n", encoding="utf-8")
    catalog = g6p.load_g4_scope_catalog(
        tmp_path,
        g4_pool_path=pool_path,
        g4_cache_dir=g4_cache,
        g4_fasta_path=fasta_path,
    )
    ver_hashes = catalog["scopes"]["verified_455_pdb_ids"]["seq_hashes"]
    assert "orig_hash_bindingdb" in ver_hashes
    assert "truncated_observed_cif_hash" in ver_hashes


def test_pr653_round2_p2_empty_rescue_cohort_and_search_invocation(tmp_path: Path) -> None:
    """Round 2 P2: analyze_rescue_leakage handles empty cohort cleanly and expansion build invokes run_rescue_leakage_searches."""
    g6p = _import_updated_module(
        BENCH_DIR / "step11_g6_sealed_r5_pipeline.py",
        "step11_g6_sealed_r5_pipeline",
    )
    src = Path(g6p.__file__).read_text(encoding="utf-8")
    assert "run_rescue_leakage_searches(cache_root, out_dir, action_log=log)" in src

    cache_root = tmp_path / "work"
    out_dir = tmp_path / "out"
    cache_root.mkdir()
    out_dir.mkdir()
    (cache_root / "ref_full_map.json").write_text("[]", encoding="utf-8")
    (cache_root / "ref_site_map.json").write_text("[]", encoding="utf-8")
    (cache_root / "prior_cohorts.json").write_text(
        json.dumps({"unique_pdb_ids": [], "cohorts": {}}), encoding="utf-8"
    )
    (cache_root / "ref_ligands.json").write_text(
        json.dumps({"canonical_smiles": [], "inchikeys": []}), encoding="utf-8"
    )
    # No mm_rescue_*.tsv files exist at all -> empty cohort must NOT raise FileNotFoundError!
    res = g6p.analyze_rescue_leakage(cache_root, out_dir, [])
    assert res["n_rescue_pb_pass_candidates"] == 0
    assert res["empty_rescue_cohort"] is True
    assert all(m["pre_lit_clean_count"] == 0 for m in res["modes"].values())

    # Round-2 Codex P2: _rescue_search_artifacts_valid rejects stale/mismatched FASTA or empty-skipped metadata.
    for fname in (
        "ref_full.fasta",
        "ref_site.fasta",
        "query_full.fasta",
    ):
        (cache_root / fname).write_text(">r\nACDEFGHIKLMNPQRSTVWY\n", encoding="utf-8")
    (out_dir / "rescue_query_full.fasta").write_text(">q0\nACDEFGHIKLMNPQRSTVWY\n", encoding="utf-8")
    (out_dir / "rescue_query_site.fasta").write_text(">q0\nACDEF\n", encoding="utf-8")
    tsvs = (
        "mm_rescue_full.tsv",
        "mm_rescue_full_short.tsv",
        "mm_rescue_site.tsv",
        "mm_rescue_site_short.tsv",
    )
    for tsv in tsvs:
        (out_dir / tsv).write_text("", encoding="utf-8")
    assert g6p._rescue_search_artifacts_valid(cache_root, out_dir) is False
    valid_meta = {
        "query_fasta_sha256": {
            "rescue_query_full.fasta": g6p.sha256_file(out_dir / "rescue_query_full.fasta"),
            "rescue_query_site.fasta": g6p.sha256_file(out_dir / "rescue_query_site.fasta"),
        },
        "raw_reference_sha256_before": {
            "ref_full.fasta": g6p.sha256_file(cache_root / "ref_full.fasta"),
            "ref_site.fasta": g6p.sha256_file(cache_root / "ref_site.fasta"),
            "query_full.fasta": g6p.sha256_file(cache_root / "query_full.fasta"),
            "ref_full_map.json": g6p.sha256_file(cache_root / "ref_full_map.json"),
            "ref_site_map.json": g6p.sha256_file(cache_root / "ref_site_map.json"),
        },
        "output_tsv_sha256": {tsv: g6p.sha256_file(out_dir / tsv) for tsv in tsvs},
        "searches": {"rescue_full_local": {"returncode": 0}},
    }
    meta_file = out_dir / "rescue_alignment_artifacts.json"
    meta_file.write_text(json.dumps(valid_meta), encoding="utf-8")
    assert g6p._rescue_search_artifacts_valid(cache_root, out_dir) is True
    # Rewriting query FASTA must invalidate reuse!
    (out_dir / "rescue_query_full.fasta").write_text(">q0\nWWWWWWWWWWWWWWWWWWWW\n", encoding="utf-8")
    assert g6p._rescue_search_artifacts_valid(cache_root, out_dir) is False


def test_pr653_round3_p2_rescue_search_requires_tsv_digests_and_lit_cohort_digest(
    tmp_path: Path,
) -> None:
    """Round 3 Codex P2/P1: missing output_tsv_sha256 fails closed; rescue_lit_scan_results binds ordered cohort digest."""
    g6p = _import_updated_module(
        BENCH_DIR / "step11_g6_sealed_r5_pipeline.py",
        "step11_g6_sealed_r5_pipeline",
    )
    cache_root = tmp_path / "work"
    out_dir = tmp_path / "out"
    cache_root.mkdir()
    out_dir.mkdir()
    for fname in (
        "ref_full.fasta",
        "ref_site.fasta",
        "query_full.fasta",
        "ref_full_map.json",
        "ref_site_map.json",
    ):
        (cache_root / fname).write_text("dummy", encoding="utf-8")
    (out_dir / "rescue_query_full.fasta").write_text(">q0\nACDEF\n", encoding="utf-8")
    (out_dir / "rescue_query_site.fasta").write_text(">q0\nACDEF\n", encoding="utf-8")
    tsvs = (
        "mm_rescue_full.tsv",
        "mm_rescue_full_short.tsv",
        "mm_rescue_site.tsv",
        "mm_rescue_site_short.tsv",
    )
    for tsv in tsvs:
        (out_dir / tsv).write_text("hit\n", encoding="utf-8")

    # Missing output_tsv_sha256 AND missing per-search output_sha256 MUST return False (never skip check).
    meta_no_tsv_hashes = {
        "query_fasta_sha256": {
            "rescue_query_full.fasta": g6p.sha256_file(out_dir / "rescue_query_full.fasta"),
            "rescue_query_site.fasta": g6p.sha256_file(out_dir / "rescue_query_site.fasta"),
        },
        "raw_reference_sha256_before": {
            fname: g6p.sha256_file(cache_root / fname)
            for fname in (
                "ref_full.fasta",
                "ref_site.fasta",
                "query_full.fasta",
                "ref_full_map.json",
                "ref_site_map.json",
            )
        },
        "searches": {"rescue_full_local": {"returncode": 0}},
    }
    (out_dir / "rescue_alignment_artifacts.json").write_text(
        json.dumps(meta_no_tsv_hashes), encoding="utf-8"
    )
    assert g6p._rescue_search_artifacts_valid(cache_root, out_dir) is False

    # Partial output_tsv_sha256 (missing one TSV) MUST also return False.
    meta_partial_tsv = dict(meta_no_tsv_hashes)
    meta_partial_tsv["output_tsv_sha256"] = {
        tsv: g6p.sha256_file(out_dir / tsv) for tsv in tsvs[:-1]
    }
    (out_dir / "rescue_alignment_artifacts.json").write_text(
        json.dumps(meta_partial_tsv), encoding="utf-8"
    )
    assert g6p._rescue_search_artifacts_valid(cache_root, out_dir) is False

    # Per-search output_sha256 covering all 4 TSVs is accepted, and truncating one TSV invalidates it.
    meta_per_search = dict(meta_no_tsv_hashes)
    meta_per_search["searches"] = {
        "rescue_full_local": {
            "returncode": 0,
            "output_sha256": g6p.sha256_file(out_dir / "mm_rescue_full.tsv"),
        },
        "rescue_full_short": {
            "returncode": 0,
            "output_sha256": g6p.sha256_file(out_dir / "mm_rescue_full_short.tsv"),
        },
        "rescue_site_local": {
            "returncode": 0,
            "output_sha256": g6p.sha256_file(out_dir / "mm_rescue_site.tsv"),
        },
        "rescue_site_short": {
            "returncode": 0,
            "output_sha256": g6p.sha256_file(out_dir / "mm_rescue_site_short.tsv"),
        },
    }
    (out_dir / "rescue_alignment_artifacts.json").write_text(
        json.dumps(meta_per_search), encoding="utf-8"
    )
    assert g6p._rescue_search_artifacts_valid(cache_root, out_dir) is True
    (out_dir / "mm_rescue_site.tsv").write_text("", encoding="utf-8")
    assert g6p._rescue_search_artifacts_valid(cache_root, out_dir) is False

    # P1: _rescue_query_cohort_digest binds ordered candidate identity & is checked before reusing rescue_lit_scan_results.json.
    q_a = [
        {"pdb_id": "9AAA", "ligand_ccd": "L1", "inchikey": "IK1", "canonical_smiles": "CCO"},
        {"pdb_id": "9BBB", "ligand_ccd": "L2", "inchikey": "IK2", "canonical_smiles": "CCN"},
    ]
    q_reordered = [q_a[1], q_a[0]]
    q_mutated = [q_a[0], {**q_a[1], "inchikey": "IK2_MOD"}]
    d_a = g6p._rescue_query_cohort_digest(q_a)
    assert len(d_a) == 64
    assert d_a != g6p._rescue_query_cohort_digest(q_reordered)
    assert d_a != g6p._rescue_query_cohort_digest(q_mutated)
    src = Path(g6p.__file__).read_text(encoding="utf-8")
    assert "rescue_query_cohort_digest_sha256" in src
    assert 'cached_lit.get("rescue_query_cohort_digest_sha256")' in src
    assert "expected_cohort_digest = _rescue_query_cohort_digest(" in src


def test_pr653_round3_p0_complex_attribution_and_derived_cache_provenance(
    tmp_path: Path,
) -> None:
    """Round 3 P0-01 & P0-02: G4 separates own-complex vs other-complex-only site hits and invalidates stale derived caches."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )

    # P0-01: Complex attribution helper distinguishes own (pdb_id, comp_id) vs other complex on same sequence.
    cs_a_legacy_plural = {"pdb_ids": ["1AAA"], "comp_ids": ["LIG1"], "contact_positions": [0, 1]}
    cs_b_source_complexes = {
        "source_complexes": [{"pdb_id": "2BBB", "comp_id": "LIG2", "chain_id": "A"}],
        "group_ids": ["G4GROUP:B"],
        "contact_positions": [2, 3],
    }
    assert (
        g4p._contact_set_belongs_to_group(
            cs_a_legacy_plural,
            "G4GROUP:A",
            {("1aaa", "LIG1")},
            {"1aaa"},
        )
        is True
    )
    assert (
        g4p._contact_set_belongs_to_group(
            cs_a_legacy_plural,
            "G4GROUP:B",
            {("2bbb", "LIG2")},
            {"2bbb"},
        )
        is False
    )
    assert (
        g4p._contact_set_belongs_to_group(
            cs_b_source_complexes,
            "G4GROUP:B",
            {("2bbb", "LIG2")},
            {"2bbb"},
        )
        is True
    )
    assert (
        g4p._contact_set_belongs_to_group(
            cs_b_source_complexes,
            "G4GROUP:A",
            {("1aaa", "LIG1")},
            {"1aaa"},
        )
        is False
    )

    # End-to-end synthetic pre-LIT check: same sequence, group A's own pocket has 100% identity to prior,
    # while group B's own pocket has 0% identity -> A gets binding_site_identity_ge_0.40,
    # B gets ONLY sequence_level_binding_site_identity_ge_0.40_other_complex_only (NOT own-complex!).
    g4_src = Path(g4p.__file__).read_text(encoding="utf-8")
    assert '"binding_site_identity_ge_0.40"' in g4_src
    assert '"sequence_level_binding_site_identity_ge_0.40_other_complex_only"' in g4_src
    assert '"attribution_mode": "group_owned_complex"' in g4_src
    assert '"attribution_mode": "sequence_level_other_complex_only"' in g4_src

    # P0-02: _derived_cache_valid rejects legacy unversioned caches and stale upstream digests.
    upstream = tmp_path / "search.m8"
    upstream.write_text("q\tt\t0.5\n", encoding="utf-8")
    legacy_cache = tmp_path / "candidate_leakage_pre_lit.json"
    legacy_cache.write_text(json.dumps({"groups_clean_pre_lit": 71}), encoding="utf-8")
    assert (
        g4p._derived_cache_valid(
            legacy_cache,
            expected_protocol=g4p.G4_PRE_LIT_CACHE_PROTOCOL,
            upstream_paths={"g4_vs_prior_m8": upstream},
        )
        is False
    )

    valid_cache = tmp_path / "leakage_final.json"
    valid_cache.write_text(
        json.dumps(
            {
                "cache_provenance": {
                    "protocol": g4p.G4_FINAL_LEAKAGE_CACHE_PROTOCOL,
                    "upstream_sha256": {"g4_vs_prior_m8": g4p.sha256_file(upstream)},
                },
                "final_clean_group_ids": [],
            }
        ),
        encoding="utf-8",
    )
    assert (
        g4p._derived_cache_valid(
            valid_cache,
            expected_protocol=g4p.G4_FINAL_LEAKAGE_CACHE_PROTOCOL,
            upstream_paths={"g4_vs_prior_m8": upstream},
        )
        is True
    )

    # Mutating upstream file invalidates derived cache!
    upstream.write_text("q\tt\t0.9\n", encoding="utf-8")
    assert (
        g4p._derived_cache_valid(
            valid_cache,
            expected_protocol=g4p.G4_FINAL_LEAKAGE_CACHE_PROTOCOL,
            upstream_paths={"g4_vs_prior_m8": upstream},
        )
        is False
    )


def test_pr653_round4_p1_build_leakage_final_rejects_unversioned_pre_lit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 4 Codex P1: build_leakage_final_stage must not stamp an unversioned pre-LIT cache with current protocol."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    cache_dir = tmp_path / "cache"
    mmseqs_dir = tmp_path / "mmseqs"
    cache_dir.mkdir()
    mmseqs_dir.mkdir()
    monkeypatch.setattr(g4p, "CACHE", cache_dir)
    monkeypatch.setattr(g4p, "MMSEQS_DIR", mmseqs_dir)
    monkeypatch.setattr(g4p, "PRIOR_COHORTS_CACHE", cache_dir / "prior_cohorts.json")

    # Legacy unversioned pre-LIT cache (no cache_provenance, stale qseq,tseq decision)
    (cache_dir / "candidate_leakage_pre_lit.json").write_text(
        json.dumps(
            {
                "clean_group_count": 1,
                "flagged_group_count": 0,
                "group_flags": {"G1": []},
                "binding_site_method_caveat": "legacy",
            }
        ),
        encoding="utf-8",
    )
    (cache_dir / "lit_ligand_leakage.json").write_text(
        json.dumps(
            {
                "candidate_keys_with_exact_hits": [],
                "candidate_keys_with_tanimoto_hits": [],
                "lit_ligands_scanned": 0,
                "all_lit_rows_accounted": True,
                "max_tanimoto": 0.0,
            }
        ),
        encoding="utf-8",
    )
    (cache_dir / "candidate_deduped.json").write_text(
        json.dumps({"groups": [{"group_id": "G1", "ligand_inchikey": "IK1"}]}),
        encoding="utf-8",
    )

    called = {"regenerated": False}

    def _spy_pre_lit(*, force: bool = False) -> dict:
        called["regenerated"] = True
        assert force is True
        raise RuntimeError("pre_lit_regeneration_required")

    monkeypatch.setattr(g4p, "run_candidate_leakage_pre_lit_stage", _spy_pre_lit)
    assert g4p._pre_lit_cache_is_current() is False
    with pytest.raises(RuntimeError, match="pre_lit_regeneration_required"):
        g4p.build_leakage_final_stage()
    assert called["regenerated"] is True
    assert not (cache_dir / "leakage_final.json").exists()


def test_pr653_round4_p1_vault_verifier_rejects_writable_root_and_subdir(
    tmp_path: Path,
) -> None:
    """Round 4 Codex P1: verify_sealed_r5_vault_lock1 enforces non-writable directory permissions on root and subdirs."""
    import hashlib

    vault = tmp_path / "locked_v1"
    sub = vault / "nested"
    sub.mkdir(parents=True)
    f1 = vault / "case_1.pdb"
    f2 = sub / "case_2.pdb"
    f1.write_bytes(b"PDB1\n")
    f2.write_bytes(b"PDB2\n")
    f1.chmod(0o400)
    f2.chmod(0o400)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "lock_state": "LOCK1_UNTOUCHED",
                "runs": {
                    "docking_runs_executed": 0,
                    "model_inferences_executed": 0,
                    "rmsd_evaluations_executed": 0,
                },
                "files": [
                    {
                        "path": "case_1.pdb",
                        "sha256": hashlib.sha256(b"PDB1\n").hexdigest(),
                    },
                    {
                        "path": "nested/case_2.pdb",
                        "sha256": hashlib.sha256(b"PDB2\n").hexdigest(),
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    try:
        # 1. Writable root (0755) + read-only files MUST fail closed with writable_directory.
        vault.chmod(0o755)
        sub.chmod(0o500)
        det = governance.detect_vault_tampering(manifest, vault)
        assert det["ok"] is False
        assert "writable_directory" in det["error_codes"]
        with pytest.raises(governance.GovernanceError) as exc_root:
            governance.verify_sealed_r5_vault_lock1(manifest, vault)
        assert exc_root.value.error_code == "writable_directory"

        # 2. Read-only root (0500) + writable nested subdir (0755) MUST also fail closed.
        vault.chmod(0o700)
        sub.chmod(0o755)
        vault.chmod(0o500)
        det_sub = governance.detect_vault_tampering(manifest, vault)
        assert det_sub["ok"] is False
        assert "writable_directory" in det_sub["error_codes"]
        with pytest.raises(governance.GovernanceError) as exc_sub:
            governance.verify_sealed_r5_vault_lock1(manifest, vault)
        assert exc_sub.value.error_code == "writable_directory"

        # 3. Both root (0500) and nested subdir (0500) read-only -> passes.
        vault.chmod(0o700)
        sub.chmod(0o500)
        vault.chmod(0o500)
        ok = governance.verify_sealed_r5_vault_lock1(manifest, vault)
        assert ok["ok"] is True
        assert ok["all_dirs_read_only"] is True
    finally:
        vault.chmod(0o700)
        sub.chmod(0o700)


def test_pr653_round4_p2_rescue_vs_existing_digests_and_global_alignment_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 4 Codex P2: rescue-vs-existing validates query/target/output digests; global alignment errors propagate."""
    g6p = _import_updated_module(
        BENCH_DIR / "step11_g6_sealed_r5_pipeline.py",
        "step11_g6_sealed_r5_pipeline",
    )
    cache_root = tmp_path / "work"
    out_dir = tmp_path / "out"
    cache_root.mkdir()
    out_dir.mkdir()
    (cache_root / "query_full.fasta").write_text(">e0\nACDEFGHIK\n", encoding="utf-8")
    (out_dir / "rescue_query_full.fasta").write_text(">q0\nACDEFGHIK\n", encoding="utf-8")
    out_tsv = out_dir / "mm_rescue_vs_existing_query.tsv"
    out_tsv.write_text("q0\te0\t1.0\t9\t0\t0\t1\t9\t1\t9\t0\t50\t9\t9\n", encoding="utf-8")
    meta = {
        "query_fasta_sha256": g6p.sha256_file(out_dir / "rescue_query_full.fasta"),
        "target_fasta_sha256": g6p.sha256_file(cache_root / "query_full.fasta"),
        "search": {
            "returncode": 0,
            "output_sha256": g6p.sha256_file(out_tsv),
        },
    }
    (out_dir / "rescue_vs_existing_artifacts.json").write_text(
        json.dumps(meta), encoding="utf-8"
    )
    assert g6p._rescue_vs_existing_artifacts_valid(cache_root, out_dir) is True

    # Mutating rescue_query_full.fasta (e.g. removing candidate A from [A, B]) MUST invalidate cache!
    (out_dir / "rescue_query_full.fasta").write_text(">q0\nWWWWWWWWW\n", encoding="utf-8")
    assert g6p._rescue_vs_existing_artifacts_valid(cache_root, out_dir) is False
    # Restore query, mutate output TSV -> MUST also invalidate cache!
    (out_dir / "rescue_query_full.fasta").write_text(">q0\nACDEFGHIK\n", encoding="utf-8")
    assert g6p._rescue_vs_existing_artifacts_valid(cache_root, out_dir) is True
    out_tsv.write_text("", encoding="utf-8")
    assert g6p._rescue_vs_existing_artifacts_valid(cache_root, out_dir) is False

    # P2 #2: Global pairwise alignment failure MUST propagate (never substitute identity=0.0).
    from Bio import Align

    q_fa = tmp_path / "q_global.fasta"
    r_fa = tmp_path / "r_global.fasta"
    q_fa.write_text(">q0|9AAA|A\nACDEFGHIK\n", encoding="utf-8")
    r_fa.write_text(">r0\nACDEFGHIK\n", encoding="utf-8")

    def _boom(self, a, b):
        raise ValueError("injected_alignment_failure")

    monkeypatch.setattr(Align.PairwiseAligner, "align", _boom)
    with pytest.raises(RuntimeError, match="global_pairwise_alignment_failed"):
        g6p.compute_global_pairwise_rejections(
            [0],
            q_fa,
            r_fa,
            {0: {"r0"}},
        )


def test_pr653_round5_p1_lit_worker_preserves_keys_beyond_100_cap_and_binds_cohort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 5 Codex P1 & P2: LIT rejection sets stay uncapped beyond 100 examples; LIT cache binds candidate cohort."""
    import gzip

    from rdkit import Chem
    from rdkit.Chem import AllChem

    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )

    # Build a synthetic LIT gzipped TSV with 100 matches for candidate A followed by 1 exact match for candidate B.
    smi_a = "CCO"
    smi_b = "c1ccccc1"
    mol_a = Chem.MolFromSmiles(smi_a)
    mol_b = Chem.MolFromSmiles(smi_b)
    can_a = Chem.MolToSmiles(mol_a, canonical=True, isomericSmiles=True)
    can_b = Chem.MolToSmiles(mol_b, canonical=True, isomericSmiles=True)
    fp_a = int(AllChem.GetMorganFingerprintAsBitVect(mol_a, 2, nBits=2048).ToBitString(), 2)
    fp_b = int(AllChem.GetMorganFingerprintAsBitVect(mol_b, 2, nBits=2048).ToBitString(), 2)

    lit_gz = tmp_path / "actives.tsv.gz"
    with gzip.open(lit_gz, "wt", encoding="utf-8") as fh:
        fh.write("id\tsmiles\n")
        for idx in range(100):
            fh.write(f"A{idx}\t{smi_a}\n")
        fh.write(f"B0\t{smi_b}\n")

    worker_res = g4p._lit_scan_worker(
        {
            "path": str(lit_gz),
            "target": "TEST_TGT",
            "table": "active",
            "candidates": [
                {"key": "IK_A", "canonical_smiles": can_a, "inchikey": "IK_A", "fp_int": fp_a},
                {"key": "IK_B", "canonical_smiles": can_b, "inchikey": "IK_B", "fp_int": fp_b},
            ],
        }
    )
    assert worker_res["exact_hit_count"] == 101
    assert len(worker_res["exact_hits"]) == 100
    assert len(worker_res["tanimoto_hits"]) == 100
    # Candidate B MUST still be in the uncapped rejection key sets!
    assert set(worker_res["exact_candidate_keys"]) == {"IK_A", "IK_B"}
    assert set(worker_res["tanimoto_candidate_keys"]) == {"IK_A", "IK_B"}

    # P2: _lit_cache_is_current rejects unversioned or cohort-mismatched LIT caches, and build_leakage_final_stage regenerates.
    cache_dir = tmp_path / "cache"
    lit_dir = tmp_path / "lit"
    (lit_dir / "T1").mkdir(parents=True)
    cache_dir.mkdir()
    (lit_dir / "T1" / "actives.tsv.gz").write_bytes(lit_gz.read_bytes())
    (lit_dir / "T1" / "decoys.tsv.gz").write_bytes(lit_gz.read_bytes())
    (lit_dir / "manifest.json").write_text(
        json.dumps({"targets": {"T1": {}}}), encoding="utf-8"
    )
    (cache_dir / "candidate_deduped.json").write_text(
        json.dumps(
            {
                "groups": [
                    {
                        "group_id": "G1",
                        "ligand_inchikey": "IK_A",
                        "ligand_canonical_smiles": can_a,
                        "ligand_morgan_ecfp4_hex": hex(fp_a),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (cache_dir / "lit_ligand_leakage.json").write_text(
        json.dumps(
            {
                "candidate_keys_with_exact_hits": [],
                "candidate_keys_with_tanimoto_hits": [],
                "lit_ligands_scanned": 0,
                "all_lit_rows_accounted": True,
                "max_tanimoto": 0.0,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(g4p, "CACHE", cache_dir)
    monkeypatch.setattr(g4p, "LIT_PERSIST", lit_dir)
    assert g4p._lit_cache_is_current() is False
    monkeypatch.setattr(g4p, "_pre_lit_cache_is_current", lambda: True)
    (cache_dir / "candidate_leakage_pre_lit.json").write_text(
        json.dumps(
            {
                "clean_group_count": 1,
                "flagged_group_count": 0,
                "group_flags": {"G1": []},
                "binding_site_method_caveat": "ok",
            }
        ),
        encoding="utf-8",
    )
    lit_regen = {"called": False}

    def _spy_lit(*, force: bool = False, workers: int = 8) -> dict:
        lit_regen["called"] = True
        assert force is True
        raise RuntimeError("lit_regeneration_required")

    monkeypatch.setattr(g4p, "run_lit_ligand_leakage_stage", _spy_lit)
    with pytest.raises(RuntimeError, match="lit_regeneration_required"):
        g4p.build_leakage_final_stage()
    assert lit_regen["called"] is True


def test_pr653_round5_p2_in_vault_manifest_must_be_read_only_and_regular(
    tmp_path: Path,
) -> None:
    """Round 5 Codex P2: sealed_r5_manifest.json residing inside locked_v1 must be regular, non-symlink, non-writable."""
    import hashlib

    vault = tmp_path / "locked_v1"
    vault.mkdir()
    data = vault / "case_1.pdb"
    data.write_bytes(b"PDB1\n")
    data.chmod(0o400)
    manifest = vault / "sealed_r5_manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "lock_state": "LOCK1_UNTOUCHED",
                "runs": {
                    "docking_runs_executed": 0,
                    "model_inferences_executed": 0,
                    "rmsd_evaluations_executed": 0,
                },
                "files": [
                    {
                        "path": "case_1.pdb",
                        "sha256": hashlib.sha256(b"PDB1\n").hexdigest(),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    try:
        # 0500 vault + 0400 data + 0666 writable manifest inside vault MUST FAIL with writable_file.
        manifest.chmod(0o666)
        vault.chmod(0o500)
        det = governance.detect_vault_tampering(manifest, vault)
        assert det["ok"] is False
        assert "writable_file" in det["error_codes"]
        with pytest.raises(governance.GovernanceError) as exc_info:
            governance.verify_sealed_r5_vault_lock1(manifest, vault)
        assert exc_info.value.error_code == "writable_file"

        # Locking the in-vault manifest to 0400 passes.
        vault.chmod(0o700)
        manifest.chmod(0o400)
        vault.chmod(0o500)
        ok = governance.verify_sealed_r5_vault_lock1(manifest, vault)
        assert ok["ok"] is True
        assert ok["all_files_read_only"] is True
        assert ok["all_dirs_read_only"] is True
    finally:
        vault.chmod(0o700)
        manifest.chmod(0o600)


def test_pr653_round6_p1_v2_qualification_validates_leakage_provenance_and_p2_rescue_lit_library_digests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 6 Codex P1 & P2: v2 qualification/audit rejects unversioned final leakage; rescue LIT cache checks manifest & library SHAs."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    cache_dir = tmp_path / "g4_cache"
    cache_dir.mkdir()
    (cache_dir / "candidate_deduped.json").write_text(
        json.dumps({"groups": [{"group_id": "G1", "ligand_inchikey": "IK1"}]}),
        encoding="utf-8",
    )
    # Legacy unversioned leakage_final.json with empty flags (no cache_provenance).
    (cache_dir / "leakage_final.json").write_text(
        json.dumps(
            {
                "final_clean_group_ids": ["G1"],
                "final_flagged_group_ids": [],
                "group_flags": {"G1": []},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(g4p, "CACHE", cache_dir)
    monkeypatch.setattr(g4p, "MMSEQS_DIR", tmp_path / "mmseqs")
    monkeypatch.setattr(g4p, "LIT_PERSIST", tmp_path / "lit")
    monkeypatch.setattr(g4p, "PRIOR_COHORTS_CACHE", cache_dir / "prior_cohorts.json")

    # 1. audit_prior_leakage_flags MUST return executed=False on unversioned final cache!
    audit = g4p.audit_prior_leakage_flags()
    assert audit["executed"] is False
    assert "leakage_final_cache_stale_or_unversioned" in audit["failures"]

    # 2. build_stage1_1_evidence AND build_unified_splits_v2 MUST call build_leakage_final_stage() when cache is stale!
    called = {"count": 0}

    def _spy_final(*, force: bool = False) -> dict:
        called["count"] += 1
        raise RuntimeError("final_leakage_validation_triggered")

    monkeypatch.setattr(g4p, "build_leakage_final_stage", _spy_final)
    with pytest.raises(RuntimeError, match="final_leakage_validation_triggered"):
        g4p.build_stage1_1_evidence(write_files=False)
    with pytest.raises(RuntimeError, match="final_leakage_validation_triggered"):
        g4p.build_unified_splits_v2(write_manifest=False)
    assert called["count"] == 2

    # 3. Round 6 P2: _rescue_lit_scan_cache_valid checks live LIT manifest SHA and every library file SHA!
    g6p = _import_updated_module(
        BENCH_DIR / "step11_g6_sealed_r5_pipeline.py",
        "step11_g6_sealed_r5_pipeline",
    )
    lit_root = tmp_path / "lit_pcba"
    lit_root.mkdir()
    act_path = lit_root / "actives.tsv.gz"
    dec_path = lit_root / "decoys.tsv.gz"
    act_path.write_bytes(b"ACTIVES_V1")
    dec_path.write_bytes(b"DECOYS_V1")
    meta_path = lit_root / "t1_meta.json"
    meta_path.write_text(
        json.dumps(
            {
                "ligand_sets": {
                    "actives_tsv_gz": {"path": str(act_path), "n": 1},
                    "decoys_tsv_gz": {"path": str(dec_path), "n": 1},
                }
            }
        ),
        encoding="utf-8",
    )
    manifest_path = lit_root / "manifest.json"
    manifest_path.write_text(
        json.dumps({"targets": {"T1": {"metadata_path": str(meta_path)}}}),
        encoding="utf-8",
    )
    q_records = [
        {"pdb_id": "9AAA", "ligand_ccd": "L1", "canonical_smiles": "CCO", "inchikey": "IK1"}
    ]
    cached_lit = {
        "rescue_query_cohort_digest_sha256": g6p._rescue_query_cohort_digest(q_records),
        "summary": {"n_queries": 1},
        "manifest_path": str(manifest_path),
        "manifest_sha256": g6p.sha256_file(manifest_path),
        "input_files": [
            {
                "target": "T1",
                "kind": "actives",
                "path": str(act_path),
                "sha256": g6p.sha256_file(act_path),
            },
            {
                "target": "T1",
                "kind": "decoys",
                "path": str(dec_path),
                "sha256": g6p.sha256_file(dec_path),
            },
        ],
    }
    assert g6p._rescue_lit_scan_cache_valid(cached_lit, q_records) is True

    # Mutating a library file invalidates cached rescue LIT scan even when cohort & manifest are unchanged!
    act_path.write_bytes(b"ACTIVES_V2_NEW_OVERLAP")
    assert g6p._rescue_lit_scan_cache_valid(cached_lit, q_records) is False

    # Restoring library file but mutating manifest invalidates cached rescue LIT scan!
    act_path.write_bytes(b"ACTIVES_V1")
    assert g6p._rescue_lit_scan_cache_valid(cached_lit, q_records) is True
    manifest_path.write_text(
        json.dumps({"targets": {"T1": {"metadata_path": str(meta_path)}}, "rev": 2}),
        encoding="utf-8",
    )
    assert g6p._rescue_lit_scan_cache_valid(cached_lit, q_records) is False


def test_pr653_round7_p2_prior_ligand_rdkit_provenance_and_span_reaudit_no_double_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 7 Codex P2: pre-LIT provenance tracks prior_ligand_rdkit.json; span re-audit never double-counts clean groups."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    cache_dir = tmp_path / "cache"
    mm_dir = tmp_path / "mmseqs"
    m8_dir = mm_dir / "g4_vs_prior_align_e10"
    m8_dir.mkdir(parents=True)
    cache_dir.mkdir(parents=True)
    monkeypatch.setattr(g4p, "CACHE", cache_dir)
    monkeypatch.setattr(g4p, "MMSEQS_DIR", mm_dir)
    monkeypatch.setattr(g4p, "PRIOR_COHORTS_CACHE", cache_dir / "prior_cohorts.json")

    upstream = g4p._pre_lit_upstream_paths()
    assert "prior_ligand_rdkit.json" in upstream
    assert "target_sequences.json" in upstream
    assert "candidate_endpoints.json" in upstream
    assert "prior_sequences.fasta" in upstream

    # P2 #2: One-group fixture with gap-inflated legacy hit (alnlen=85, span=70 of 100)
    # and span-rebuilt leakage_final.json where group_flags={"G1": []} (already clean).
    # Must report clean_group_count_legacy=0, clean_group_count_span=1 (NEVER 2!).
    m8_path = tmp_path / "g4_prior.m8"
    # query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits
    m8_path.write_text(
        "cseq_h1\tpseq_r1\t0.50\t85\t100\t100\t1\t70\t1\t70\t1e-10\t100\n",
        encoding="utf-8",
    )
    dedup_path = tmp_path / "candidate_deduped.json"
    dedup_path.write_text(
        json.dumps({"groups": [{"group_id": "G1", "target_sequence_hashes": ["h1"]}]}),
        encoding="utf-8",
    )
    leak_path = tmp_path / "leakage_final.json"
    leak_path.write_text(
        json.dumps(
            {
                "final_clean_group_count": 1,
                "final_clean_group_ids": ["G1"],
                "group_flags": {"G1": []},
            }
        ),
        encoding="utf-8",
    )
    reaudit = g4p.reaudit_g4_vs_prior_span_coverage(
        m8_path=m8_path,
        dedup_path=dedup_path,
        leakage_final_path=leak_path,
    )
    assert reaudit["groups_total"] == 1
    assert reaudit["clean_group_count_legacy"] == 0
    assert reaudit["clean_group_count_span"] == 1
    assert reaudit["groups_becoming_clean_under_span"] == ["G1"]


def test_pr653_round8_p2_gap_inflated_12col_legacy_layout_preserved(
    tmp_path: Path,
) -> None:
    """Round 8 Codex P2: headerless 12-col legacy alignment with alnlen > qlen/tlen stays LEGACY_ALIGN_COLUMNS."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    row = ["cseq_h1", "pseq_r1", "0.50", "110", "100", "100", "1", "90", "1", "90", "1e-10", "100"]
    assert core.detect_columns(row) == core.LEGACY_ALIGN_COLUMNS
    # Classic m8 with small mismatch/gapopen (5, 1) still resolves to CLASSIC_M8_COLUMNS.
    classic_row = ["cseq_h1", "pseq_r1", "0.90", "90", "5", "1", "1", "90", "1", "90", "1e-20", "150"]
    assert core.detect_columns(classic_row) == core.CLASSIC_M8_COLUMNS

    m8_path = tmp_path / "gap_inflated.m8"
    m8_path.write_text("\t".join(row) + "\n", encoding="utf-8")
    dedup_path = tmp_path / "candidate_deduped.json"
    dedup_path.write_text(
        json.dumps({"groups": [{"group_id": "G1", "target_sequence_hashes": ["h1"]}]}),
        encoding="utf-8",
    )
    leak_path = tmp_path / "leakage_final.json"
    leak_path.write_text(
        json.dumps({"final_clean_group_count": 0, "final_clean_group_ids": [], "group_flags": {"G1": []}}),
        encoding="utf-8",
    )
    reaudit = g4p.reaudit_g4_vs_prior_span_coverage(
        m8_path=m8_path,
        dedup_path=dedup_path,
        leakage_final_path=leak_path,
    )
    assert reaudit["span_full_chain_hits"] == 1
    assert reaudit["groups_flagged_full_chain_span"] == 1
    assert reaudit["clean_group_count_span"] == 0


def test_pr653_round9_p2_self_align_cohort_digest_and_prior_fp_completeness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 9 Codex P2: ensure_clean_self_alignment_v2 verifies FASTA digests; incomplete prior FPs block clean qualification."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    mm_dir = tmp_path / "mmseqs"
    stage_dir = mm_dir / g4p.MMSEQS_CLEAN_SELF_ALIGN_V2_STAGE
    stage_dir.mkdir(parents=True)
    monkeypatch.setattr(g4p, "MMSEQS_DIR", mm_dir)

    # Cached stage was built for seq_OLD (count=1), but current cohort has seq_NEW (count=1).
    old_seqs = {"seq_OLD": "ACDEFGHIKLMNPQRSTVWY"}
    new_seqs = {"seq_NEW": "WWWWWWWWWWWWWWWWWWWW"}
    g4p._write_fasta(stage_dir / "query.fasta", old_seqs)
    g4p._write_fasta(stage_dir / "target.fasta", old_seqs)
    out_path = stage_dir / "search.m8"
    out_path.write_text("", encoding="utf-8")
    old_sha = g4p._fasta_sha256_for_map(old_seqs)
    (stage_dir / "meta.json").write_text(
        json.dumps(
            {
                "query_count": 1,
                "target_count": 1,
                "query_fasta_sha256": old_sha,
                "target_fasta_sha256": old_sha,
                "output_sha256": g4p.sha256_file(out_path),
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="FASTA cohort digest mismatch"):
        g4p.ensure_clean_self_alignment_v2(
            [{"group_id": "G_NEW", "target_sequence_hashes": ["NEW"]}],
            {"NEW": new_seqs["seq_NEW"]},
        )

    # P2 #2: Incomplete prior ligand fingerprint coverage blocks clean qualification in audit_prior_leakage_flags.
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    (cache_dir / "candidate_deduped.json").write_text(
        json.dumps({"groups": [{"group_id": "G1", "ligand_inchikey": "IK1"}]}),
        encoding="utf-8",
    )
    (cache_dir / "leakage_final.json").write_text(
        json.dumps(
            {
                "final_clean_group_ids": ["G1"],
                "final_flagged_group_ids": [],
                "group_flags": {"G1": []},
                "prior_ligand_missing_descriptor_count": 1,
                "prior_ligand_fingerprint_coverage_complete": False,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(g4p, "CACHE", cache_dir)
    monkeypatch.setattr(g4p, "_final_leakage_cache_is_current", lambda: True)
    audit = g4p.audit_prior_leakage_flags()
    assert audit["executed"] is False
    assert "prior_ligand_fingerprint_coverage_incomplete" in audit["failures"]


def test_p1_01_binding_site_cache_tracks_mmcif_and_rcsb_metadata_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1-01 adversarial regression: modifying or deleting source mmCIF or RCSB metadata invalidates binding-site and downstream leakage caches."""
    import gemmi

    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    cache_dir = tmp_path / "cache"
    struct_dir = tmp_path / "structures"
    cache_dir.mkdir()
    struct_dir.mkdir()
    monkeypatch.setattr(g4p, "CACHE", cache_dir)
    monkeypatch.setattr(g4p, "STRUCT", struct_dir)

    pid = "1tst"
    comp_id = "LIG"
    tseq_hash = "seq_hash_p1_01"
    entity_seq = "AA"

    (cache_dir / "candidate_deduped.json").write_text(
        json.dumps(
            {
                "groups": [
                    {
                        "group_id": "G1",
                        "ligand_inchikey": "IK1",
                        "target_sequence_hashes": [tseq_hash],
                        "verified_pdb_ids": [pid],
                        "verified_hits": [{"pdb_id": pid, "comp_id": comp_id}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (cache_dir / "target_sequences.json").write_text(
        json.dumps({tseq_hash: entity_seq}),
        encoding="utf-8",
    )

    chunk_paths = g4p._rcsb_chunk_cache_paths([pid])
    assert len(chunk_paths) == 1
    chunk_rel, chunk_file = next(iter(chunk_paths.items()))
    chunk_file.parent.mkdir(parents=True, exist_ok=True)

    def _write_rcsb_chunk(seq_str: str) -> None:
        chunk_file.write_text(
            json.dumps(
                {
                    "requested_ids": [pid],
                    "returned_count": 1,
                    "cache_provenance": {
                        "schema_version": g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
                        "query_sha256": g4p.sha256_text(g4p.RCSB_FULL_QUERY),
                        "with_sequences": True,
                        "requested_ids": [pid],
                    },
                    "entries": {
                        pid: {
                            "rcsb_id": pid.upper(),
                            "polymer_entities": [
                                {
                                    "entity_id": "1",
                                    "auth_asym_ids": ["A"],
                                    "sequence": seq_str,
                                }
                            ],
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

    def _write_synthetic_mmcif(lig_x: float) -> Path:
        st = gemmi.Structure()
        st.name = pid.upper()
        model = gemmi.Model("1")
        chain_a = gemmi.Chain("A")
        for seq_idx, x_coord in ((1, 0.0), (2, 20.0)):
            res = gemmi.Residue()
            res.name = "ALA"
            res.seqid = gemmi.SeqId(str(seq_idx))
            res.label_seq = seq_idx
            atom = gemmi.Atom()
            atom.name = "CA"
            atom.element = gemmi.Element("C")
            atom.pos = gemmi.Position(x_coord, 0.0, 0.0)
            res.add_atom(atom)
            chain_a.add_residue(res)
        lig = gemmi.Residue()
        lig.name = comp_id
        lig.seqid = gemmi.SeqId("101")
        lig_atom = gemmi.Atom()
        lig_atom.name = "C1"
        lig_atom.element = gemmi.Element("C")
        lig_atom.pos = gemmi.Position(lig_x, 0.0, 0.0)
        lig.add_atom(lig_atom)
        chain_a.add_residue(lig)
        model.add_chain(chain_a)
        st.add_model(model)
        cif_path = struct_dir / f"{pid}.cif"
        st.make_mmcif_document().write_file(str(cif_path))
        return cif_path

    _write_rcsb_chunk(entity_seq)
    cif_path = _write_synthetic_mmcif(lig_x=2.0)

    # 1. Initial extraction succeeds and records mmCIF + RCSB provenance.
    bs1 = g4p._extract_candidate_binding_sites()
    assert bs1["contact_sets_by_target_seq"][tseq_hash][0]["contact_positions"] == [0]
    prov1 = bs1["cache_provenance"]
    assert prov1["protocol"] == g4p.G4_CONTACT_CACHE_PROTOCOL
    assert prov1["verified_pdb_ids"] == [pid]
    assert (
        prov1["rcsb_chunk_schema_version"]
        == g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION
    )
    assert prov1["mmcif_sha256"][pid] == g4p.sha256_file(cif_path)
    assert prov1["rcsb_metadata_chunk_sha256"][chunk_rel] == g4p.sha256_file(chunk_file)
    assert g4p._contact_sites_cache_is_current() is True

    # 2. Unchanged structure reuses cache without re-reading mmCIF.
    def _fail_read_structure(*_args, **_kwargs):
        raise AssertionError("gemmi.read_structure should not run on cache hit")

    monkeypatch.setattr(gemmi, "read_structure", _fail_read_structure)
    bs_hit = g4p._extract_candidate_binding_sites()
    assert bs_hit["contact_sets_by_target_seq"][tseq_hash][0]["contact_positions"] == [0]
    monkeypatch.undo()
    monkeypatch.setattr(g4p, "CACHE", cache_dir)
    monkeypatch.setattr(g4p, "STRUCT", struct_dir)

    # 3. Modifying the source mmCIF invalidates contact & downstream caches and recomputes contacts.
    _write_synthetic_mmcif(lig_x=19.0)
    assert g4p._contact_sites_cache_is_current() is False
    assert g4p._pre_lit_cache_is_current() is False
    assert g4p._final_leakage_cache_is_current() is False
    bs2 = g4p._extract_candidate_binding_sites()
    assert bs2["contact_sets_by_target_seq"][tseq_hash][0]["contact_positions"] == [1]
    assert g4p._contact_sites_cache_is_current() is True

    # 4. Modifying or deleting RCSB metadata chunk invalidates contact cache.
    _write_rcsb_chunk("GG")
    assert g4p._contact_sites_cache_is_current() is False
    _write_rcsb_chunk(entity_seq)
    assert g4p._contact_sites_cache_is_current() is True
    chunk_file.unlink()
    assert g4p._contact_sites_cache_is_current() is False
    _write_rcsb_chunk(entity_seq)
    assert g4p._contact_sites_cache_is_current() is True

    # 5. Deleting the source mmCIF invalidates cache; re-extraction clears stale contacts (UNKNOWN downstream).
    cif_path.unlink()
    assert g4p._contact_sites_cache_is_current() is False
    assert g4p._pre_lit_cache_is_current() is False
    bs3 = g4p._extract_candidate_binding_sites()
    assert bs3["contact_sets_by_target_seq"] == {}
    assert bs3["summary"]["missing_cif_or_metadata"] == 1
    assert bs3["cache_provenance"]["mmcif_sha256"][pid] is None
    assert bs3["cache_provenance"]["mmcif_missing_pdb_ids"] == [pid]
    assert g4p._contact_sites_cache_is_current() is True

    # 6. Forged cache claiming mmcif_sha256=None while smuggling contact sets for that PDB fails closed.
    bs_path = cache_dir / "candidate_binding_sites.json"
    forged = json.loads(bs_path.read_text(encoding="utf-8"))
    forged["contact_sets_by_target_seq"] = {
        tseq_hash: [
            {
                "pdb_ids": [pid],
                "comp_ids": [comp_id],
                "chains": ["A"],
                "group_ids": ["G1"],
                "source_complexes": [
                    {"pdb_id": pid, "comp_id": comp_id, "chain": "A", "group_id": "G1"}
                ],
                "contact_positions": [1],
                "contact_residue_count": 1,
                "target_seq_length": 2,
            }
        ]
    }
    bs_path.write_text(json.dumps(forged), encoding="utf-8")
    assert g4p._contact_sites_cache_is_current() is False

    # 7. Restoring the deleted mmCIF invalidates the missing-file cache so contacts are re-extracted.
    bs_path.write_text(json.dumps(bs3), encoding="utf-8")
    assert g4p._contact_sites_cache_is_current() is True
    _write_synthetic_mmcif(lig_x=2.0)
    assert g4p._contact_sites_cache_is_current() is False
    bs4 = g4p._extract_candidate_binding_sites()
    assert bs4["contact_sets_by_target_seq"][tseq_hash][0]["contact_positions"] == [0]
    assert g4p._contact_sites_cache_is_current() is True


def test_p1_07_rcsb_chunk_cache_query_seq_schema_provenance_and_force(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1-07 adversarial regression: RCSB chunk keys/provenance bind query, sequence mode, schema, and force refresh."""
    import gemmi

    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    cache_dir = tmp_path / "cache"
    struct_dir = tmp_path / "structures"
    cache_dir.mkdir()
    struct_dir.mkdir()
    monkeypatch.setattr(g4p, "CACHE", cache_dir)
    monkeypatch.setattr(g4p, "STRUCT", struct_dir)

    pid = "1p07"
    comp_id = "LIG"
    tseq_hash = "seq_hash_p1_07"
    entity_seq = "AA"
    calls: list[tuple[str, list[str]]] = []
    response_epoch = {"value": 0}

    def _fake_rcsb_graphql(
        query: str, ids: list[str], *, retries: int = 5
    ) -> dict:
        calls.append((query, list(ids)))
        entity_id = str(response_epoch["value"] + 1)
        raw_entries = []
        for raw_pid in ids:
            raw_entries.append(
                {
                    "rcsb_id": raw_pid.upper(),
                    "rcsb_accession_info": {"initial_release_date": "2020-01-01"},
                    "exptl": [{"method": "X-RAY DIFFRACTION"}],
                    "rcsb_entry_info": {"resolution_combined": 2.0},
                    "nonpolymer_entities": [
                        {
                            "rcsb_nonpolymer_entity_container_identifiers": {
                                "nonpolymer_comp_id": comp_id,
                                "auth_asym_ids": ["A"],
                            },
                            "nonpolymer_comp": {
                                "chem_comp": {
                                    "id": comp_id,
                                    "name": "LIGAND",
                                    "formula": "C",
                                    "type": "non-polymer",
                                },
                                "rcsb_chem_comp_descriptor": {
                                    "InChIKey": "IKP07",
                                    "SMILES": "CCO",
                                },
                            },
                        }
                    ],
                    "polymer_entities": [
                        {
                            "rcsb_polymer_entity_container_identifiers": {
                                "entity_id": entity_id,
                                "auth_asym_ids": ["A"],
                            },
                            "entity_poly": {
                                "pdbx_seq_one_letter_code_can": entity_seq,
                            },
                        }
                    ],
                }
            )
        return {"data": {"entries": raw_entries}}

    monkeypatch.setattr(g4p, "_rcsb_graphql", _fake_rcsb_graphql)

    # 1. Query A (with_sequences=False) must not satisfy Query B (with_sequences=True).
    query_a = g4p.RCSB_LIGHT_QUERY
    query_b = g4p.RCSB_FULL_QUERY
    res_a = g4p.fetch_entries_graphql(
        [pid],
        cache_subdir="p1_07_query_switch",
        query=query_a,
        with_sequences=False,
        batch_size=10,
    )
    assert res_a["request_count"] == 1
    assert calls == [(query_a, [pid])]
    assert "polymer_entities" not in res_a["entries"][pid]
    paths_a = g4p._rcsb_chunk_cache_paths(
        [pid],
        cache_subdir="p1_07_query_switch",
        query=query_a,
        with_sequences=False,
        schema_version=g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
    )
    res_b = g4p.fetch_entries_graphql(
        [pid],
        cache_subdir="p1_07_query_switch",
        query=query_b,
        with_sequences=True,
        batch_size=10,
    )
    assert res_b["request_count"] == 1
    assert len(calls) == 2
    assert calls[-1] == (query_b, [pid])
    assert (
        res_b["entries"][pid]["polymer_entities"][0]["sequence"] == entity_seq
    )
    paths_b = g4p._rcsb_chunk_cache_paths(
        [pid],
        cache_subdir="p1_07_query_switch",
        query=query_b,
        with_sequences=True,
        schema_version=g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
    )
    assert set(paths_a).isdisjoint(paths_b)

    # 2. Same query with_sequences False -> True triggers a fresh request.
    query_same = "query same no sequence binding"
    res_seq_false = g4p.fetch_entries_graphql(
        [pid],
        cache_subdir="p1_07_seq_mode_switch",
        query=query_same,
        with_sequences=False,
        batch_size=10,
    )
    assert res_seq_false["request_count"] == 1
    assert len(calls) == 3
    assert "polymer_entities" not in res_seq_false["entries"][pid]
    res_seq_true = g4p.fetch_entries_graphql(
        [pid],
        cache_subdir="p1_07_seq_mode_switch",
        query=query_same,
        with_sequences=True,
        batch_size=10,
    )
    assert res_seq_true["request_count"] == 1
    assert len(calls) == 4
    assert (
        res_seq_true["entries"][pid]["polymer_entities"][0]["sequence"]
        == entity_seq
    )
    paths_seq_false = g4p._rcsb_chunk_cache_paths(
        [pid],
        cache_subdir="p1_07_seq_mode_switch",
        query=query_same,
        with_sequences=False,
        schema_version=g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
    )
    paths_seq_true = g4p._rcsb_chunk_cache_paths(
        [pid],
        cache_subdir="p1_07_seq_mode_switch",
        query=query_same,
        with_sequences=True,
        schema_version=g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
    )
    assert set(paths_seq_false).isdisjoint(paths_seq_true)

    # Minimal extraction cache fixture for provenance validation tests.
    (cache_dir / "candidate_deduped.json").write_text(
        json.dumps(
            {
                "groups": [
                    {
                        "group_id": "G1",
                        "ligand_inchikey": "IKP07",
                        "target_sequence_hashes": [tseq_hash],
                        "verified_pdb_ids": [pid],
                        "verified_hits": [{"pdb_id": pid, "comp_id": comp_id}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (cache_dir / "target_sequences.json").write_text(
        json.dumps({tseq_hash: entity_seq}),
        encoding="utf-8",
    )
    st = gemmi.Structure()
    st.name = pid.upper()
    model = gemmi.Model("1")
    chain_a = gemmi.Chain("A")
    for seq_idx, x_coord in ((1, 0.0), (2, 20.0)):
        res = gemmi.Residue()
        res.name = "ALA"
        res.seqid = gemmi.SeqId(str(seq_idx))
        res.label_seq = seq_idx
        atom = gemmi.Atom()
        atom.name = "CA"
        atom.element = gemmi.Element("C")
        atom.pos = gemmi.Position(x_coord, 0.0, 0.0)
        res.add_atom(atom)
        chain_a.add_residue(res)
    lig = gemmi.Residue()
    lig.name = comp_id
    lig.seqid = gemmi.SeqId("101")
    lig_atom = gemmi.Atom()
    lig_atom.name = "C1"
    lig_atom.element = gemmi.Element("C")
    lig_atom.pos = gemmi.Position(2.0, 0.0, 0.0)
    lig.add_atom(lig_atom)
    chain_a.add_residue(lig)
    model.add_chain(chain_a)
    st.add_model(model)
    st.make_mmcif_document().write_file(str(struct_dir / f"{pid}.cif"))

    full_chunk_paths = g4p._rcsb_chunk_cache_paths(
        [pid],
        query=g4p.RCSB_FULL_QUERY,
        with_sequences=True,
        schema_version=g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
    )
    assert len(full_chunk_paths) == 1
    full_chunk_rel, full_chunk_file = next(iter(full_chunk_paths.items()))
    full_chunk_file.parent.mkdir(parents=True, exist_ok=True)

    def _valid_chunk_payload(seq_str: str = entity_seq) -> dict:
        return {
            "requested_ids": [pid],
            "returned_count": 1,
            "entries": {
                pid: {
                    "rcsb_id": pid.upper(),
                    "polymer_entities": [
                        {
                            "entity_id": "1",
                            "auth_asym_ids": ["A"],
                            "sequence": seq_str,
                        }
                    ],
                }
            },
            "cache_provenance": {
                "schema_version": g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
                "query_sha256": g4p.sha256_text(g4p.RCSB_FULL_QUERY),
                "with_sequences": True,
                "requested_ids": [pid],
            },
        }

    # 3. Legacy/tampered chunks are never auto-approved by fetch or cache validator.
    legacy_payload = _valid_chunk_payload()
    legacy_payload.pop("cache_provenance")
    full_chunk_file.write_text(json.dumps(legacy_payload), encoding="utf-8")
    calls_before = len(calls)
    legacy_res = g4p.fetch_entries_graphql(
        [pid],
        cache_subdir=g4p.G4_CONTACT_RCSB_CACHE_SUBDIR,
        query=g4p.RCSB_FULL_QUERY,
        with_sequences=True,
        batch_size=g4p.G4_CONTACT_RCSB_BATCH_SIZE,
    )
    assert legacy_res["request_count"] == 1
    assert len(calls) == calls_before + 1
    refreshed = json.loads(full_chunk_file.read_text(encoding="utf-8"))
    assert refreshed["cache_provenance"] == {
        "schema_version": g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
        "query_sha256": g4p.sha256_text(g4p.RCSB_FULL_QUERY),
        "with_sequences": True,
        "requested_ids": [pid],
    }

    tamper_cases = (
        {"schema_version": "betelgeuze.rcsb_graphql_chunk/v1_legacy"},
        {"query_sha256": "0" * 64},
        {"with_sequences": False},
        {"requested_ids": ["9zzz"]},
    )
    for mutation in tamper_cases:
        tampered = _valid_chunk_payload()
        tampered["cache_provenance"].update(mutation)
        full_chunk_file.write_text(json.dumps(tampered), encoding="utf-8")
        calls_before = len(calls)
        tampered_res = g4p.fetch_entries_graphql(
            [pid],
            cache_subdir=g4p.G4_CONTACT_RCSB_CACHE_SUBDIR,
            query=g4p.RCSB_FULL_QUERY,
            with_sequences=True,
            batch_size=g4p.G4_CONTACT_RCSB_BATCH_SIZE,
        )
        assert tampered_res["request_count"] == 1, mutation
        assert len(calls) == calls_before + 1, mutation

    bs0 = g4p._extract_candidate_binding_sites()
    assert g4p._contact_sites_cache_is_current() is True
    assert (
        bs0["cache_provenance"]["rcsb_chunk_schema_version"]
        == g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION
    )
    assert bs0["cache_provenance"]["rcsb_query_sha256"] == g4p.sha256_text(
        g4p.RCSB_FULL_QUERY
    )
    assert (
        bs0["cache_provenance"]["rcsb_metadata_chunk_sha256"][full_chunk_rel]
        == g4p.sha256_file(full_chunk_file)
    )
    assert bs0["contact_sets_by_target_seq"][tseq_hash][0]["contact_positions"] == [
        0
    ]

    bs_path = cache_dir / "candidate_binding_sites.json"
    invalid_chunk_payloads = []
    no_prov = _valid_chunk_payload()
    no_prov.pop("cache_provenance")
    invalid_chunk_payloads.append(no_prov)
    for mutation in (
        {"schema_version": "betelgeuze.rcsb_graphql_chunk/v1_legacy"},
        {"query_sha256": "0" * 64},
    ):
        invalid = _valid_chunk_payload()
        invalid["cache_provenance"].update(mutation)
        invalid_chunk_payloads.append(invalid)
    for invalid_payload in invalid_chunk_payloads:
        full_chunk_file.write_text(json.dumps(invalid_payload), encoding="utf-8")
        forged_bs = json.loads(bs_path.read_text(encoding="utf-8"))
        forged_bs["cache_provenance"]["rcsb_metadata_chunk_sha256"][
            full_chunk_rel
        ] = g4p.sha256_file(full_chunk_file)
        bs_path.write_text(json.dumps(forged_bs), encoding="utf-8")
        assert g4p._contact_sites_cache_is_current() is False

    calls_before = len(calls)
    bs_repaired = g4p._extract_candidate_binding_sites()
    assert len(calls) == calls_before + 1
    assert g4p._contact_sites_cache_is_current() is True

    forged_bs = json.loads(bs_path.read_text(encoding="utf-8"))
    forged_bs["cache_provenance"]["rcsb_chunk_schema_version"] = "old_schema"
    bs_path.write_text(json.dumps(forged_bs), encoding="utf-8")
    assert g4p._contact_sites_cache_is_current() is False
    bs_path.write_text(json.dumps(bs_repaired), encoding="utf-8")
    assert g4p._contact_sites_cache_is_current() is True

    # 4. Changed query must fetch anew rather than re-certify old chunk data under new query SHA.
    original_query = g4p.RCSB_FULL_QUERY
    changed_query = original_query + "\n# p1_07 changed query"
    response_epoch["value"] = 1
    calls_before = len(calls)
    monkeypatch.setattr(g4p, "RCSB_FULL_QUERY", changed_query)
    bs_changed = g4p._extract_candidate_binding_sites()
    assert len(calls) == calls_before + 1
    assert calls[-1] == (changed_query, [pid])
    assert bs_changed["cache_provenance"]["rcsb_query_sha256"] == g4p.sha256_text(
        changed_query
    )
    assert bs_changed["cache_provenance"]["rcsb_query_sha256"] != g4p.sha256_text(
        original_query
    )
    changed_chunk_paths = g4p._rcsb_chunk_cache_paths(
        [pid],
        query=changed_query,
        with_sequences=True,
        schema_version=g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
    )
    changed_rel, changed_file = next(iter(changed_chunk_paths.items()))
    assert changed_rel != full_chunk_rel
    changed_payload = json.loads(changed_file.read_text(encoding="utf-8"))
    assert changed_payload["cache_provenance"]["query_sha256"] == g4p.sha256_text(
        changed_query
    )
    assert (
        changed_payload["entries"][pid]["polymer_entities"][0]["entity_id"]
        == "2"
    )
    old_payload = json.loads(full_chunk_file.read_text(encoding="utf-8"))
    assert old_payload["entries"][pid]["polymer_entities"][0]["entity_id"] == "1"
    assert g4p._contact_sites_cache_is_current() is True

    # 5. force=True propagates to fetch_entries_graphql and refreshes the chunk on disk.
    observed_fetch_force: list[bool | None] = []
    real_fetch = g4p.fetch_entries_graphql

    def _spy_fetch(*args: object, **kwargs: object) -> dict:
        observed_fetch_force.append(kwargs.get("force"))
        return real_fetch(*args, **kwargs)

    monkeypatch.setattr(g4p, "fetch_entries_graphql", _spy_fetch)
    response_epoch["value"] = 2
    calls_before = len(calls)
    bs_forced = g4p._extract_candidate_binding_sites(force=True)
    assert observed_fetch_force == [True]
    assert len(calls) == calls_before + 1
    assert calls[-1] == (changed_query, [pid])
    forced_payload = json.loads(changed_file.read_text(encoding="utf-8"))
    assert forced_payload["entries"][pid]["polymer_entities"][0]["entity_id"] == "3"
    assert forced_payload["cache_provenance"]["query_sha256"] == g4p.sha256_text(
        changed_query
    )
    assert (
        bs_forced["cache_provenance"]["rcsb_metadata_chunk_sha256"][changed_rel]
        == g4p.sha256_file(changed_file)
    )
    assert g4p._contact_sites_cache_is_current() is True


def test_pr654_t1_rcsb_chunk_loader_prefers_v2_over_trailing_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #654 Thread 1: legacy chunks must not overwrite v2 provenance chunks."""
    g4p = _import_updated_module(
        BENCH_DIR / "step11_g4_bindingdb_pipeline.py",
        "step11_g4_bindingdb_pipeline",
    )
    query_sha = "a" * 64
    v2_payload = {
        "requested_ids": ["1abc"],
        "returned_count": 1,
        "entries": {"1abc": {"rcsb_id": "1ABC", "marker": "v2"}},
        "cache_provenance": {
            "schema_version": g4p.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
            "query_sha256": query_sha,
            "with_sequences": True,
            "requested_ids": ["1abc"],
        },
    }
    legacy_payload = {
        "requested_ids": ["1abc"],
        "returned_count": 1,
        "entries": {"1abc": {"rcsb_id": "1ABC", "marker": "legacy"}},
    }
    assert g4p._is_v2_provenance_rcsb_chunk(v2_payload) is True
    assert g4p._is_v2_provenance_rcsb_chunk(legacy_payload) is False
    for mutation in (
        {"schema_version": "betelgeuze.rcsb_graphql_chunk/v1_legacy"},
        {"query_sha256": "not-a-sha"},
        {"query_sha256": "A" * 64},
        {"with_sequences": "yes"},
        {"requested_ids": "1abc"},
    ):
        bad = json.loads(json.dumps(v2_payload))
        bad["cache_provenance"].update(mutation)
        assert g4p._is_v2_provenance_rcsb_chunk(bad) is False, mutation

    cache_dir = tmp_path / "rcsb_full_candidate"
    cache_dir.mkdir()
    (cache_dir / "chunk_00000000000000000001.json").write_text(
        json.dumps(v2_payload), encoding="utf-8"
    )
    (cache_dir / "chunk_zzzzzzzzzzzzzzzzzzzz.json").write_text(
        json.dumps(legacy_payload), encoding="utf-8"
    )
    loaded = g4p._load_rcsb_chunks(cache_dir)
    assert loaded["entries"] == {"1abc": {"rcsb_id": "1ABC", "marker": "v2"}}
    assert loaded["file_count"] == 2
    assert loaded["v2_chunk_file_count"] == 1
    assert loaded["legacy_chunk_file_count"] == 1
    assert loaded["ignored_legacy_chunk_files"] == 1
    assert loaded["used_legacy_fallback"] is False

    # Legacy-only frozen caches keep fallback; require_provenance disables it.
    legacy_dir = tmp_path / "legacy_only"
    legacy_dir.mkdir()
    (legacy_dir / "chunk_zzzzzzzzzzzzzzzzzzzz.json").write_text(
        json.dumps(legacy_payload), encoding="utf-8"
    )
    legacy_loaded = g4p._load_rcsb_chunks(legacy_dir)
    assert legacy_loaded["entries"] == legacy_payload["entries"]
    assert legacy_loaded["ignored_legacy_chunk_files"] == 0
    assert legacy_loaded["used_legacy_fallback"] is True
    required_loaded = g4p._load_rcsb_chunks(legacy_dir, require_provenance=True)
    assert required_loaded["entries"] == {}
    assert required_loaded["ignored_legacy_chunk_files"] == 1
    assert required_loaded["used_legacy_fallback"] is False

    # The directory-scan funnel diagnostic must also prefer v2 entries.
    cache_root = tmp_path / "funnel_cache"
    funnel_chunks = cache_root / "rcsb_full_candidate"
    funnel_chunks.mkdir(parents=True)
    seq = "A" * 20
    stale_seq = "C" * 20
    (cache_root / "candidate_endpoints.json").write_text(
        json.dumps(
            {
                "records": [
                    {
                        "record_id": "R1",
                        "target_sequence_hashes": ["h1"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (cache_root / "target_sequences.json").write_text(
        json.dumps({"h1": seq}), encoding="utf-8"
    )
    (cache_root / "candidate_ligand_matches.json").write_text(
        json.dumps(
            {
                "matches": {"R1": [{"pdb_id": "1abc"}]},
                "match_summary": {
                    "records_with_ligand_match": 1,
                    "records_without_ligand_match": 0,
                },
            }
        ),
        encoding="utf-8",
    )
    (cache_root / "candidate_verified_metadata.json").write_text(
        json.dumps({"records": {}, "summary": {}}), encoding="utf-8"
    )
    v2_funnel = json.loads(json.dumps(v2_payload))
    v2_funnel["entries"] = {
        "1abc": {
            "rcsb_id": "1ABC",
            "polymer_entities": [{"sequence": seq}],
        }
    }
    legacy_funnel = json.loads(json.dumps(legacy_payload))
    legacy_funnel["entries"] = {
        "1abc": {
            "rcsb_id": "1ABC",
            "polymer_entities": [{"sequence": stale_seq}],
        }
    }
    (funnel_chunks / "chunk_00000000000000000001.json").write_text(
        json.dumps(v2_funnel), encoding="utf-8"
    )
    (funnel_chunks / "chunk_zzzzzzzzzzzzzzzzzzzz.json").write_text(
        json.dumps(legacy_funnel), encoding="utf-8"
    )
    monkeypatch.setattr(g4p, "CACHE", cache_root)
    diag = g4p.build_funnel_sequence_mismatch_diagnostic(sample_size=10)
    assert diag["exact_counts"]["records_verified_after_sequence_check"] == 1
    assert (
        diag["exact_counts"]["records_with_no_verifying_sequence_match"] == 0
    )
