"""CPU-only tests for Step 11 Stage 2.5 W1 G4 affinity/exposure audit."""

from __future__ import annotations

import ast
import csv
import hashlib
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))
import step11_stage2_5_w1_g4_affinity_audit as audit  # noqa: E402

EVIDENCE_DIR = BENCH_DIR / "evidence" / "step11_stage2_5" / "w1"
MAIN_JSON = EVIDENCE_DIR / "step11_stage2_5_w1_g4_affinity_audit.json"
MAIN_MD = EVIDENCE_DIR / "step11_stage2_5_w1_g4_affinity_audit.md"
TIER_A_CSV = EVIDENCE_DIR / "tier_a_evidence.csv"
CLEAN_CSV = EVIDENCE_DIR / "clean_groups_18.csv"
CONFLICT_CSV = EVIDENCE_DIR / "conflict_groups_16.csv"
EVIDENCE_REL_DIR = Path("benchmarks/docking_search_v2/evidence/step11_stage2_5/w1")
EXPECTED_EVIDENCE_RELATIVE_PATHS = {
    "main_markdown": EVIDENCE_REL_DIR / "step11_stage2_5_w1_g4_affinity_audit.md",
    "tier_a_evidence_csv": EVIDENCE_REL_DIR / "tier_a_evidence.csv",
    "clean_groups_csv": EVIDENCE_REL_DIR / "clean_groups_18.csv",
    "conflict_groups_csv": EVIDENCE_REL_DIR / "conflict_groups_16.csv",
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _validate_recorded_evidence_relative_path(recorded_path: object, expected_rel: Path) -> PurePosixPath:
    """Check the recorded provenance path without trusting its absolute prefix."""
    expected = PurePosixPath(expected_rel.as_posix())
    if expected.is_absolute() or any(part in ("", ".", "..") for part in expected.parts):
        raise ValueError(f"invalid expected repo-relative path: {expected_rel!s}")
    if not isinstance(recorded_path, str) or not recorded_path or recorded_path.strip() != recorded_path:
        raise ValueError("recorded evidence path must be a non-empty trimmed string")
    if "\x00" in recorded_path or "\\" in recorded_path:
        raise ValueError(f"recorded evidence path contains forbidden characters: {recorded_path!r}")
    if recorded_path.startswith("/"):
        raw_parts = recorded_path.split("/")[1:]
        if not raw_parts or any(part in ("", ".", "..") for part in raw_parts):
            raise ValueError(f"recorded evidence path is not canonical: {recorded_path!r}")
        recorded_parts = PurePosixPath(recorded_path).parts
        if recorded_parts[-len(expected.parts) :] != expected.parts:
            raise ValueError(
                f"recorded evidence path does not end with expected repo-relative path "
                f"{expected.as_posix()!r}: {recorded_path!r}"
            )
    else:
        raw_parts = recorded_path.split("/")
        if any(part in ("", ".", "..") for part in raw_parts):
            raise ValueError(f"recorded evidence path is not canonical: {recorded_path!r}")
        if PurePosixPath(recorded_path) != expected:
            raise ValueError(
                f"recorded evidence path is not the expected repo-relative path "
                f"{expected.as_posix()!r}: {recorded_path!r}"
            )
    return expected


def _resolve_evidence_file(meta: dict, key: str, *, root: Path = ROOT) -> Path:
    """Validate one frozen metadata entry against the current trusted root copy.

    Historical absolute paths in the frozen JSON prove provenance only. They
    are never used as a fallback for reading, stat'ing, or hashing: the target
    is always reconstructed from the expected repo-relative path under ``root``.
    """
    if key not in EXPECTED_EVIDENCE_RELATIVE_PATHS:
        raise ValueError(f"unexpected evidence key: {key!r}")
    if not isinstance(meta, dict):
        raise ValueError(f"evidence metadata for {key!r} must be an object")
    expected_rel = EXPECTED_EVIDENCE_RELATIVE_PATHS[key]
    _validate_recorded_evidence_relative_path(meta.get("path"), expected_rel)
    expected_sha = meta.get("sha256")
    expected_bytes = meta.get("bytes")
    if (
        not isinstance(expected_sha, str)
        or len(expected_sha) != 64
        or any(ch not in "0123456789abcdefABCDEF" for ch in expected_sha)
    ):
        raise ValueError(f"invalid sha256 metadata for {key!r}")
    if not isinstance(expected_bytes, int) or isinstance(expected_bytes, bool) or expected_bytes < 0:
        raise ValueError(f"invalid byte size metadata for {key!r}")
    root_resolved = Path(root).resolve()
    target = (root_resolved / expected_rel).resolve()
    if not target.is_relative_to(root_resolved):
        raise ValueError(f"evidence path escapes trusted root {root_resolved}: {target}")
    if not target.is_file():
        raise ValueError(f"evidence file missing under trusted root: {target}")
    size = target.stat().st_size
    if size != expected_bytes:
        raise ValueError(f"evidence file size mismatch for {key!r}: {size} != {expected_bytes}")
    digest = _sha256(target)
    if digest != expected_sha:
        raise ValueError(f"evidence file sha256 mismatch for {key!r}: {digest} != {expected_sha}")
    return target


def _copy_frozen_evidence_dir(target_root: Path) -> Path:
    dest = target_root / EVIDENCE_REL_DIR
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(EVIDENCE_DIR, dest)
    return dest


@pytest.fixture(scope="module")
def evidence() -> dict:
    return json.loads(MAIN_JSON.read_text(encoding="utf-8"))


class TestPureParsingAndFailClosedHelpers:
    @pytest.mark.parametrize(
        "raw,status,value",
        [
            ("2.1", "numeric", 2.1),
            (" 10 ", "numeric", 10.0),
            (">10", "censored", None),
            ("<0.5", "censored", None),
            ("~3", "censored", None),
            ("", "missing", None),
            ("abc", "unparseable", None),
            ("0", "nonpositive", None),
            ("-1", "nonpositive", None),
            ("nan", "nonfinite", None),
        ],
    )
    def test_parse_affinity_exact(self, raw, status, value):
        out = audit.parse_affinity_exact(raw)
        assert out["status"] == status
        assert out["value_nm"] == value

    def test_ph_temp_and_condition_tier_boundaries(self):
        assert audit.parse_ph_exact("5.0")["valid_tier_a"] is True
        assert audit.parse_ph_exact("9.0")["valid_tier_a"] is True
        assert audit.parse_ph_exact("4.9")["valid_tier_a"] is False
        assert audit.parse_ph_exact("9.1")["valid_tier_a"] is False
        assert audit.parse_ph_exact("")["status"] == "missing"
        assert audit.parse_temperature_exact("4")["valid_tier_a"] is True
        assert audit.parse_temperature_exact("45 C")["valid_tier_a"] is True
        assert audit.parse_temperature_exact("22°C")["value_c"] == 22.0
        assert audit.parse_temperature_exact("4C")["valid_tier_a"] is True
        assert audit.parse_temperature_exact("46")["valid_tier_a"] is False
        assert audit.parse_temperature_exact("not-a-temp")["status"] == "invalid"
        assert (
            audit.classify_tier_conditions(
                audit.parse_ph_exact("7.5"), audit.parse_temperature_exact("22")
            )
            == "Tier-A_Strict"
        )
        assert (
            audit.classify_tier_conditions(
                audit.parse_ph_exact(""), audit.parse_temperature_exact("22")
            )
            == "Tier-B_Relaxed-Conditions"
        )

    def test_parse_pdb_cell_and_formula(self):
        ok = audit.parse_pdb_id_cell_exact("7VIF, 7ew2;7ew2")
        assert ok["status"] == "ok"
        assert ok["pdb_ids"] == ["7ew2", "7vif"]
        bad = audit.parse_pdb_id_cell_exact("7VIF,XXXX")
        assert bad["status"] == "malformed"
        assert bad["invalid_tokens"] == ["XXXX"]
        assert audit.parse_pdb_id_cell_exact("")["status"] == "empty"
        assert audit.formula_heavy_atom_count("C19 H34 N O5 P") == 26
        assert audit.formula_heavy_atom_count("C13 H16 O3 S2") == 18
        assert audit.formula_heavy_atom_count("") is None

    def test_full_chain_threshold_and_qaln_contact_identity(self):
        hit = {
            "fident": 0.30,
            "qstart": 1,
            "qend": 80,
            "qlen": 100,
            "tstart": 1,
            "tend": 80,
            "tlen": 100,
        }
        assert audit.is_full_chain_hit(hit) is True
        assert audit.is_full_chain_hit({**hit, "fident": 0.299}) is False
        assert audit.is_full_chain_hit({**hit, "qend": 79}) is False
        assert audit.is_full_chain_hit({}) is False
        aln = {
            "qstart": 10,
            "qaln": "ACX-DE",
            "taln": "ACCDDE",
            "alnlen": 6,
        }
        # Contact positions are 0-based; qstart=10 maps to index 9.
        # 9 A/A, 10 C/C, 11 X/C rejected, 12 D/D, 13 E/E;
        # the query gap consumes no query position.
        assert audit.qaln_contact_identity(aln, [9, 10, 11, 12, 13]) == pytest.approx(4 / 5)
        assert audit.qaln_contact_identity(aln, []) == 0.0
        assert audit.qaln_contact_identity({**aln, "alnlen": 5}, [10]) == 0.0

    def test_sequence_matching_and_coordinate_mapping_fail_closed(self):
        target = (
            "MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQAPILSRVGDGTQDNLSGAEKAVQVK"
            "VKALPDAQFEVVHSLAKWKRQTLGQHDFSAGEGLYTHMKALRPDEDRLSPLHSVYVDQW"
            "DWERVMGDGERQFSTLKSTVEAIWAGIKATEAAVSEEFGLAPFLPDQIHFVHSQELLSR"
            "YPDLDAKGRERAIAKDLGAVFLVGIGGKLSDGHRHDVRAPDYDDWSTPSELGHAGLNGD"
            "ILVWNPVLEDAFELSSMGIRVDADTLKHQLALTGDEDRLELEWHQALLRGEMPQTIGGG"
            "IGQSRLTMLLLQLPHIGQVQAGVWPAAVRESVPSLL"
        )
        thash = audit.sha256_text(target)
        exact = audit.match_entity_sequence_to_targets(target, {"t": target})
        assert exact and exact[0]["match_kind"] == "exact"
        sub = target[4:34]
        matched = audit.match_entity_sequence_to_targets(sub, {thash: target})
        assert len(matched) == 1
        assert matched[0]["match_kind"] == "pdb_substring_of_target"
        assert matched[0]["offset"] == 4
        assert audit.map_entity_contact_indices_to_target([0, 3, 9999], matched[0]) == [4, 7]
        exact_contact = audit.map_entity_contact_indices_to_target([0, 3], exact[0])
        assert exact_contact == [0, 3]
        long_entity = "GG" + target + "GG"
        match_long = audit.match_entity_sequence_to_targets(long_entity, {thash: target})
        assert match_long and match_long[0]["match_kind"] == "target_substring_of_pdb"
        assert audit.map_entity_contact_indices_to_target([2, 5], match_long[0]) == [0, 3]
        # A short entity (<20 aa) is never sufficient evidence.
        assert audit.match_entity_sequence_to_targets("ACDEFGHIKL", {thash: target}) == []
        # Ambiguous internal repeat fails closed.
        repeated = "ACDEFGHIKL" * 4
        assert audit.match_entity_sequence_to_targets("ACDEFGHIKL" * 2, {"r": repeated}) == []
        with pytest.raises(ValueError):
            audit.map_entity_contact_indices_to_target([1], {"match_kind": "bogus"})

    def test_dedup_conflict_filter_and_median(self):
        def rec(rid, value):
            return {
                "record_id": rid,
                "target_seq_sha256": "t",
                "target_sequence_sha256": "t",
                "target_sequence_hashes": ["t"],
                "ligand_inchikey": "ik",
                "ligand_canonical_smiles": "CC",
                "ligand_formula": "C2H6",
                "ligand_morgan_ecfp4_hex": "1",
                "assay_type": "Ki",
                "value_nm": value,
                "tier_conditions": "Tier-A_Strict",
                "pdb_ids": ["3b92"],
                "reactant_set_id": rid,
            }

        kept = audit.dedup_affinity_groups_independent([rec("r1", 1.0), rec("r2", 2.0)])
        assert kept["kept_groups"] == 1 and kept["conflict_groups"] == 0
        assert kept["groups"][0]["median_nM"] == pytest.approx(math.sqrt(2.0))
        conflict = audit.dedup_affinity_groups_independent([rec("r1", 1.0), rec("r2", 100.0)])
        assert conflict["kept_groups"] == 0 and conflict["conflict_groups"] == 1
        assert conflict["conflicts"][0]["status"] == "conflict_dropped"
        with pytest.raises(ValueError):
            audit.dedup_affinity_groups_independent([rec("r1", 1.0) | {"assay_type": "IC50"}])

    def test_split_assignment_deterministic_and_component_integrity(self):
        items = [f"i{i:02d}" for i in range(20)]
        comps = {item: f"c{i // 5}" for i, item in enumerate(items)}
        a = audit.assign_splits_independent(items, comps)
        b = audit.assign_splits_independent(list(reversed(items)), comps)
        assert a["item_to_split"] == b["item_to_split"]
        assert a["target_counts"]["train"] == 12
        assert a["target_counts"]["dev"] == 3
        assert a["target_counts"]["calibration"] == 2
        assert a["target_counts"]["independent_eval"] == 3
        assert sum(a["actual_counts"].values()) == len(items)
        for cid in set(comps.values()):
            splits = {a["item_to_split"][it] for it, c in comps.items() if c == cid}
            assert len(splits) == 1

    def test_tanimoto_and_ecfp4_hex(self):
        a = (1 << 10).to_bytes(256, "big").hex()
        b = ((1 << 10) | (1 << 20)).to_bytes(256, "big").hex()
        assert audit.tanimoto_from_hex(a, a) == 1.0
        assert audit.tanimoto_from_hex(a, b) == 0.5
        assert audit.tanimoto_from_hex("", "") == 0.0

    def test_rescan_endpoint_verifier_detects_tamper(self):
        raw = {
            "record_id": "BDB:1:Ki",
            "assay_type": "Ki",
            "value_nm": 2.1,
            "reactant_set_id": "1",
            "ligand_provided_inchikey": "AAAA-BBBB-CCCC",
            "pdb_ids": ["7vif"],
            "target_sequence_hashes": [audit.sha256_text("ACDEFGHIKLMNPQRSTVWY")],
            "target_sequence_sha256": audit.sha256_text("ACDEFGHIKLMNPQRSTVWY"),
            "doi": "10.1/x",
            "pmid": "1",
            "ligand_canonical_smiles": "CC",
            "ligand_inchikey": "AAAA-BBBB-CCCC",
            "ligand_formula": "C2H6",
            "ligand_morgan_ecfp4_hex": "1",
            "tier_conditions": "Tier-A_Strict",
            "ph": audit.parse_ph_exact("7.5"),
            "temp_c": audit.parse_temperature_exact("22"),
            "ph_raw": "7.5",
            "temp_raw": "22",
            "target_name": "X",
            "target_organism": "Homo sapiens",
            "ligand_name": "L",
            "target_sequences": ["ACDEFGHIKLMNPQRSTVWY"],
        }
        ep = {k: v for k, v in raw.items() if k not in {"target_name", "target_organism", "ligand_name", "target_sequences", "ph_raw", "temp_raw"}}
        good = audit.verify_rescan_against_endpoints([raw], [ep])
        assert good["all_fields_match"] is True
        assert good["mismatch_count"] == 0
        tampered = dict(raw, value_nm=3.0)
        bad = audit.verify_rescan_against_endpoints([tampered], [ep])
        assert bad["all_fields_match"] is False
        assert bad["mismatch_count"] == 1


class TestSyntheticExposureFailClosed:
    def test_clean_candidate_sets_do_not_fail(self):
        out = audit.evaluate_exposure_overlaps(
            ["8ABC", "8XYZ"],
            {
                "training_manifest_4269": ["1AAA"],
                "eval_canonical_900_unique_pdb": ["2BBB"],
                "historical_docking_rmsd_models_union": ["3CCC"],
                "locked_v1_sealed_runs": [],
            },
        )
        assert out["fail_closed"] is False
        assert out["failures"] == {}
        assert out["overlap_counts"] == {
            "eval_canonical_900_unique_pdb": 0,
            "historical_docking_rmsd_models_union": 0,
            "locked_v1_sealed_runs": 0,
            "training_manifest_4269": 0,
        }

    @pytest.mark.parametrize(
        "role",
        [
            "training_manifest_4269",
            "eval_canonical_900_unique_pdb",
            "historical_docking_rmsd_models_union",
            "locked_v1_sealed_runs",
        ],
    )
    def test_injected_exposure_overlap_fails_closed(self, role):
        exposure = {
            "training_manifest_4269": [],
            "eval_canonical_900_unique_pdb": [],
            "historical_docking_rmsd_models_union": [],
            "locked_v1_sealed_runs": [],
        }
        exposure[role] = ["9zzz"]
        out = audit.evaluate_exposure_overlaps(["9ZZZ", "8abc"], exposure)
        assert out["fail_closed"] is True
        assert out["failures"] == {role: ["9ZZZ"]}
        assert out["overlap_counts"][role] == 1

    def test_exposure_is_case_insensitive_and_fail_closed_roles_are_honored(self):
        out = audit.evaluate_exposure_overlaps(
            ["9abC"],
            {"strict_scope": ["9ABC"], "training_manifest_4269": ["9abc"]},
            fail_closed_roles=("training_manifest_4269",),
        )
        assert out["fail_closed"] is True
        assert out["failures"] == {"training_manifest_4269": ["9ABC"]}
        only_scope = audit.evaluate_exposure_overlaps(
            ["9ABC"], {"strict_scope": ["9abc"]}, fail_closed_roles=()
        )
        assert only_scope["fail_closed"] is False
        assert only_scope["overlap_counts"]["strict_scope"] == 1


class TestZeroTorchZeroNetworkImport:
    def test_subprocess_import_with_torch_blocked(self):
        code = (
            "import sys; sys.modules['torch']=None; "
            f"sys.path.insert(0, {str(BENCH_DIR)!r}); "
            "import step11_stage2_5_w1_g4_affinity_audit as a; "
            "assert a.SCHEMA_ID.startswith('betelgeuze.step11_stage2_5_w1'); "
            "print(a.G4_EXPECTED_MIN_EVAL_N)"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == "200"

    def test_no_top_level_network_or_ml_imports(self):
        tree = ast.parse((BENCH_DIR / "step11_stage2_5_w1_g4_affinity_audit.py").read_text())
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module.split(".")[0])
        assert not modules & {"torch", "requests", "urllib", "socket", "subprocess", "openai", "httpx"}


class TestCommittedEvidence:
    def test_evidence_files_present_and_under_2mib(self, evidence):
        for path in (MAIN_JSON, MAIN_MD, TIER_A_CSV, CLEAN_CSV, CONFLICT_CSV):
            assert path.is_file(), path
            assert path.stat().st_size > 0
        assert MAIN_JSON.stat().st_size < 2 * 1024 * 1024
        assert MAIN_MD.stat().st_size < 2 * 1024 * 1024
        assert evidence["schema_id"] == audit.SCHEMA_ID
        assert evidence["audit_status"] == "READY_FOR_CENTRAL_REVIEW"
        assert evidence["gate_checks_passed"] is True
        assert set(evidence["evidence_files"]) == set(EXPECTED_EVIDENCE_RELATIVE_PATHS)
        for key, meta in evidence["evidence_files"].items():
            p = _resolve_evidence_file(meta, key, root=ROOT)
            assert p == (ROOT / EXPECTED_EVIDENCE_RELATIVE_PATHS[key]).resolve()
            assert p.stat().st_size == meta["bytes"]
            assert _sha256(p) == meta["sha256"], key

    def test_non_sealing_and_gate_blocked(self, evidence):
        assert evidence["claim_flags"] == {
            "calibrated": False,
            "claim_safe": False,
            "product_qualified": False,
            "scientific_validity_green": False,
            "scientifically_validated": False,
        }
        ns = evidence["non_sealing_zero_torch_zero_network"]
        assert ns["G4_STATUS"] == "BLOCKED"
        assert ns["G6_STATUS"] == "BLOCKED"
        assert ns["STAGE2_TRAINING_AUTHORIZED"] is False
        assert ns["all_five_claim_flags_false"] is True
        assert ns["sealed"] is False and ns["vault_sealed"] is False
        assert ns["trained"] is False and ns["docked"] is False and ns["model_inference"] is False
        assert ns["locked_v1_exists"] is False
        gate = evidence["g4_gate_result"]
        assert gate["G4_STATUS"] == "BLOCKED"
        assert gate["G4_TIER_A_STRICT_PASS"] is False
        assert gate["promotion_authorized"] is False
        assert gate["sealing_authorized"] is False
        assert gate["training_authorized"] is False
        assert all(evidence["critical_checks"].values())

    def test_existing_tier_a_counts_and_deficit(self, evidence):
        gate = evidence["g4_gate_result"]
        assert gate["independent_tier_a_eval_counts"] == {"Kd": 0, "Ki": 2}
        assert gate["max_tier_a_eval_count"] == 2
        assert gate["deficit_to_min_eval_n_for_max_assay"] == 198
        assert gate["per_assay_deficit_to_min_eval_n"] == {"Kd": 200, "Ki": 198}
        assert gate["newly_eligible_tier_a_eval_group_count"] == 0
        assert gate["tier_a_clean_group_count"] == 3
        rows = evidence["tier_a_evidence"]
        assert len(rows) == 3
        by_record = {r["raw_provenance"][0]["record_id"]: r for r in rows}
        assert set(by_record) == {"BDB:48497:Ki", "BDB:42188:Ki", "BDB:42196:Ki"}
        assert by_record["BDB:48497:Ki"]["split"] == "train"
        eval_rows = [r for r in rows if r["split"] == "independent_eval"]
        assert {r["raw_provenance"][0]["record_id"] for r in eval_rows} == {
            "BDB:42188:Ki",
            "BDB:42196:Ki",
        }
        assert all(r["assay_type"] == "Ki" for r in rows)
        assert all(r["newly_eligible_vs_stage1_4_baseline"] is False for r in rows)
        assert {r["raw_provenance"][0]["raw_value_cell"].strip() for r in rows} == {"10", "2.1", "5.9"}
        assert by_record["BDB:48497:Ki"]["structure_3d_verification"]["valid_pdbs"] == ["3b92"]
        assert by_record["BDB:42188:Ki"]["structure_3d_verification"]["valid_pdbs"] == ["7vif"]
        assert by_record["BDB:42196:Ki"]["structure_3d_verification"]["valid_pdbs"] == ["7ew2"]
        for r in rows:
            rp = r["raw_provenance"][0]
            assert rp["raw_value_parse_status"] == "numeric"
            assert rp["raw_value_cell_has_inequality_operator"] is False
            assert rp["source_raw"] == audit.DIRECT_RAW_LABEL
            assert rp["license"]["license"] == "CC BY 4.0"
            assert rp["value_matches_raw_cell"] is True
            assert r["conditions"]["all_ph_in_tier_a_range"] is True
            assert r["conditions"]["all_temp_in_tier_a_range"] is True
        checks = evidence["tier_a_raw_provenance_checks"]
        assert checks["record_count"] == 3
        assert checks["all_clean_3d_verified"] is True
        assert checks["all_3d_valid_hits"] is True
        assert checks["no_inequality_operator_in_raw_cells"] is True

    def test_committed_csvs_match_evidence(self, evidence):
        with TIER_A_CSV.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert len(rows) == 3
        assert all(r["assay_type"] == "Ki" for r in rows)
        assert [r["record_id"] for r in rows] == ["BDB:42188:Ki", "BDB:42196:Ki", "BDB:48497:Ki"] or set(
            r["record_id"] for r in rows
        ) == {"BDB:42188:Ki", "BDB:42196:Ki", "BDB:48497:Ki"}
        with CLEAN_CSV.open(newline="", encoding="utf-8") as fh:
            clean = list(csv.DictReader(fh))
        assert len(clean) == 18
        assert {r["group_id"] for r in clean} == {
            g["group_id"] for g in evidence["clean_groups"]
        }
        with CONFLICT_CSV.open(newline="", encoding="utf-8") as fh:
            conflicts = list(csv.DictReader(fh))
        assert len(conflicts) == 16
        assert len(evidence["conflict_groups"]) == 16
        md = MAIN_MD.read_text(encoding="utf-8")
        assert "G4" in md
        for phrase in ("2/200", "198", "7vif", "7ew2", "3b92", "0"):
            assert phrase in md

    def test_raw_archive_reconciliation_and_no_ic50_substitution(self, evidence):
        raw = evidence["raw_archive_independent_rescan"]
        assert raw["total_rows"] == 3_247_008
        assert raw["raw_candidate_records"] == 2628
        assert raw["expected_endpoint_records"] == 2628
        assert raw["endpoint_assay_counts"] == {"Kd": 445, "Ki": 2183}
        assert raw["source_counts"][audit.DIRECT_RAW_LABEL] == 93_088
        assert raw["direct_counts"]["direct_rows"] == 93_088
        assert raw["direct_counts"]["numeric_endpoint_rows"] == 2625
        assert raw["direct_counts"]["ic50_or_ec50_only_rows"] == 3732
        assert raw["direct_counts"]["other_non_numeric_affinity_rows"] == 448
        assert raw["endpoint_exclusion_accounting"]["ic50_ec50_substitution_performed"] is False
        assert raw["endpoint_exclusion_accounting"]["censored_inequality_promoted"] is False
        recon = raw["reconciliation_to_stage1_4_endpoints"]
        assert recon["all_fields_match"] is True
        assert recon["mismatch_count"] == 0
        assert recon["missing_in_raw"] == [] and recon["extra_in_raw"] == []
        assert recon["raw_record_count"] == recon["endpoint_record_count"] == 2628

    def test_prior_cohort_and_lit_provenance_checks(self, evidence):
        prior = evidence["prior_cohort_provenance_reverification"]["summary"]
        assert prior["all_nine_pdb_sha256_match"] is True
        assert prior["cohort_count_computed"] == prior["cohort_count_expected"] == 9
        assert prior["union_pdb_count_computed"] == prior["union_pdb_count_expected"] == 5084
        assert prior["ligand_cache_sha256_matches"] is True
        assert prior["prior_fasta_sha256_matches"] is True
        assert prior["prior_fasta_count_matches"] is True
        assert prior["prior_fasta_sequence_count"] == 3454
        lit = evidence["independent_verification"]["lit_cache_provenance_and_recompute"]
        assert lit["passed"] is True
        assert lit["errors"] == []

    def test_strict_3d_audit_rejects_near_miss_false_positives(self, evidence):
        st = evidence["independent_verification"]["strict_3d_ligand_contacting_chain_audit"]
        assert st["verified_record_count"] == 577
        assert st["baseline_confirmed_record_count"] == 576
        assert st["hits_total"] == 1185
        assert st["valid_hits"] == 1165
        assert st["invalid_hits"] == 20
        assert st["records_with_any_valid_hit"] == 569
        assert len(st["records_with_all_hits_invalid"]) == 8
        assert st["valid_unique_pdbs"] == 448
        assert st["reason_counts"] == {
            "ligand_instance_heavy_atom_count_or_contact_mismatch": 5,
            "no_ligand_contacting_chain_sequence_match": 15,
            "valid": 1165,
        }
        invalid = {(h["record_id"], h["pdb_id"], h["comp_id"]) for h in st["invalid_hits_list"]}
        assert ("BDB:1073760:Ki", "2v6n", "XP1") in invalid
        assert ("BDB:25521:Ki", "1gja", "135") in invalid
        assert ("BDB:33475:Ki", "1j3k", "WRA") in invalid
        assert ("BDB:393707:Kd", "5gsa", "73K") in invalid
        dedup = evidence["independent_verification"]["dedup"]
        assert dedup["baseline_group_count"] == 328
        assert dedup["independent_kept_group_count"] == 329
        assert dedup["shared_baseline_group_count"] == 328
        assert dedup["independent_conflict_group_count"] == 16
        assert dedup["extra_independent_group_ids"] == ["G4GROUP:ef1fe289efc575d3da63"]
        leak = evidence["independent_verification"]["leakage_flag_recomputation"]
        assert leak["shared_group_flag_diff_count"] == 0
        assert leak["flag_diffs"] == []
        assert leak["clean_group_ids_match_baseline"] is True
        assert evidence["independent_verification"]["split_recomputation"]["matches_baseline_projection"] is True

    def test_splits_and_clean_group_invariants(self, evidence):
        split = evidence["independent_verification"]["split_recomputation"]
        assert split["group_count"] == 18
        assert split["clean_group_ids_match_baseline"] is True
        assert split["comparison_mismatch_count"] == 0
        assert split["edge_counts_match_baseline"] is True
        assert split["tier_counts"] == {"Tier-A_Strict": 3, "Tier-B_Relaxed-Conditions": 15}
        assert split["split_actual_counts"] == {
            "train": 9,
            "dev": 3,
            "calibration": 0,
            "independent_eval": 6,
        }
        assert split["independent_tier_a_strict_independent_eval_counts"] == {"Ki": 2}
        assert split["baseline_tier_a_strict_independent_eval_counts"] == {"Ki": 2}
        assert split["projected_component_count"] == split["modal_component_count"] == 9
        assert len(evidence["clean_groups"]) == 18

    def test_exposure_clean_and_tier_a_zero_and_external_policy_dependency(self, evidence):
        exp = evidence["exposure_audit"]
        assert exp["verdict"]["clean_18_fail_closed_zero"] is True
        assert exp["verdict"]["tier_a_3_fail_closed_zero"] is True
        assert exp["verdict"]["locked_v1_exists"] is False
        assert exp["verdict"]["vault_sealed"] is False
        g4 = exp["matrix"]["g4"]
        for key in ("clean_18_all_referenced_pdbs", "clean_18_verified_pdbs", "tier_a_3_all_referenced_pdbs", "tier_a_3_verified_pdbs"):
            row = g4[key]
            assert row["fail_closed"] is False
            assert row["training_overlap_count"] == 0
            assert row["eval_overlap_count"] == 0
            assert row["historical_docking_overlap_count"] == 0
            assert row["locked_v1_overlap_count"] == 0
            assert row["failures"] == {}
        external = exp["matrix"]["external"]
        union = external["external_non1801_union"]
        assert union["candidate_count"] == 875
        assert union["training_overlap_count"] == 8
        assert union["eval_overlap_count"] == 16
        assert union["historical_docking_overlap_count"] == 24
        assert union["strict_prior_g4_scope_overlap_count"] == 68
        assert union["locked_v1_overlap_count"] == 0
        affected = external["affected_87_pb_pass_candidates"]
        assert affected["candidate_count"] == 87
        assert affected["fail_closed"] is False
        assert all(affected[k] == 0 for k in (
            "training_overlap_count",
            "eval_overlap_count",
            "historical_docking_overlap_count",
            "strict_prior_g4_scope_overlap_count",
            "locked_v1_overlap_count",
        ))
        targets = external["affected_87_external_targets"]
        assert targets["candidate_count"] == 21
        assert targets["strict_prior_g4_scope_overlap_count"] == 7
        assert targets["training_overlap_count"] == 0
        assert targets["eval_overlap_count"] == 0
        assert targets["historical_docking_overlap_count"] == 0
        snap = exp["external_pools_snapshot"]
        assert snap["external_union_count"] == 875
        assert snap["affected_87_count"] == 87
        assert all(v["matches_prior_evidence"] for v in snap["set_comparisons_to_previous_stage2_2_2_w1"].values())
        policy = snap["p1_08_policy_dependency"]
        assert policy["strict_verbatim_protocol_v2_K"] == 101
        assert policy["K_if_non1801_dicovery_pools_excluded"] == 96
        assert "owner" in policy["required_owner_decision"].lower()
        findings = " ".join(evidence["findings_and_limitations"]["findings"])
        limitations = " ".join(evidence["findings_and_limitations"]["limitations"])
        assert "P1-08" in findings or "policy" in findings.lower()
        assert "owner" in limitations.lower()


class TestPortableEvidencePaths:
    def test_relocated_checkout_validates_copied_evidence_files(self, tmp_path, evidence):
        relocated = tmp_path / "relocated-checkout"
        _copy_frozen_evidence_dir(relocated)
        for key, meta in evidence["evidence_files"].items():
            resolved = _resolve_evidence_file(meta, key, root=relocated)
            expected = (relocated / EXPECTED_EVIDENCE_RELATIVE_PATHS[key]).resolve()
            assert resolved == expected
            assert resolved.is_relative_to(relocated.resolve())
            assert resolved.is_file()

    @pytest.mark.parametrize(
        ("damage", "match"),
        [
            ("missing", "missing"),
            ("changed", "sha256"),
        ],
    )
    def test_copy_errors_not_masked_by_historical_absolute_path(self, tmp_path, evidence, damage, match):
        relocated = tmp_path / damage
        _copy_frozen_evidence_dir(relocated)
        rel = EXPECTED_EVIDENCE_RELATIVE_PATHS["clean_groups_csv"]
        target = relocated / rel
        if damage == "missing":
            target.unlink()
        else:
            raw = bytearray(target.read_bytes())
            raw[0] ^= 0x01
            target.write_bytes(bytes(raw))
        meta = evidence["evidence_files"]["clean_groups_csv"]
        # In the original checkout meta["path"] exists and still has the frozen
        # hash; validation must inspect only the current trusted root copy.
        with pytest.raises(ValueError, match=match):
            _resolve_evidence_file(meta, "clean_groups_csv", root=relocated)

    def test_same_name_wrong_directory_and_recorded_path_escape_rejected(self, tmp_path, evidence):
        meta = evidence["evidence_files"]["clean_groups_csv"]
        bad_paths = [
            "/tmp/somewhere-else/clean_groups_18.csv",
            "/tmp/benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/../w1/clean_groups_18.csv",
            "/tmp/benchmarks/docking_search_v2/evidence/step11_stage2_5/other/clean_groups_18.csv",
            "clean_groups_18.csv",
        ]
        for bad_path in bad_paths:
            with pytest.raises(ValueError, match="recorded evidence path"):
                _resolve_evidence_file({**meta, "path": bad_path}, "clean_groups_csv", root=ROOT)

        relocated = tmp_path / "same-name-wrong-dir"
        evidence_dir = _copy_frozen_evidence_dir(relocated)
        wrong_dir = relocated / "some-other-dir"
        wrong_dir.mkdir()
        target = relocated / EXPECTED_EVIDENCE_RELATIVE_PATHS["clean_groups_csv"]
        shutil.move(str(target), str(wrong_dir / target.name))
        with pytest.raises(ValueError, match="missing"):
            _resolve_evidence_file(meta, "clean_groups_csv", root=relocated)
        assert (wrong_dir / target.name).is_file()
        assert evidence_dir.is_dir()

    @pytest.mark.parametrize(
        ("damage", "match"),
        [
            ("changed_size", "size"),
            ("changed_same_size", "sha256"),
            ("wrong_key", "expected repo-relative path"),
        ],
    )
    def test_content_or_metadata_tamper_rejected(self, tmp_path, evidence, damage, match):
        relocated = tmp_path / damage
        _copy_frozen_evidence_dir(relocated)
        rel = EXPECTED_EVIDENCE_RELATIVE_PATHS["tier_a_evidence_csv"]
        target = relocated / rel
        meta = dict(evidence["evidence_files"]["tier_a_evidence_csv"])
        if damage == "changed_size":
            target.write_bytes(target.read_bytes() + b"x")
        elif damage == "changed_same_size":
            raw = bytearray(target.read_bytes())
            raw[0] ^= 0x01
            target.write_bytes(bytes(raw))
        else:
            meta["path"] = str(target).replace("tier_a_evidence.csv", "clean_groups_18.csv")
        with pytest.raises(ValueError, match=match):
            _resolve_evidence_file(meta, "tier_a_evidence_csv", root=relocated)

    def test_symlink_escape_rejected_even_with_matching_bytes(self, tmp_path, evidence):
        relocated = tmp_path / "symlink-escape"
        _copy_frozen_evidence_dir(relocated)
        rel = EXPECTED_EVIDENCE_RELATIVE_PATHS["clean_groups_csv"]
        target = relocated / rel
        outside = tmp_path / "outside-scope-clean_groups_18.csv"
        shutil.copy2(target, outside)
        target.unlink()
        try:
            target.symlink_to(outside)
        except OSError:
            pytest.skip("symlinks are not available in this environment")
        with pytest.raises(ValueError, match="escapes trusted root"):
            _resolve_evidence_file(evidence["evidence_files"]["clean_groups_csv"], "clean_groups_csv", root=relocated)



def test_incomplete_copy_cannot_add_contact_positions(tmp_path):
    seq = "ACDEFGHIKLMNPQRSTVWY"
    a, b = ("LIG", "A"), ("LIG", "B")
    parsed = {
        "ligand_residues": {
            a: [{"x": x, "y": 0, "z": 0} for x in (0, 1)],
            b: [{"x": 20, "y": 0, "z": 0}],
        },
        "ligand_heavy_atom_counts": {a: 2, b: 1},
        "polymer_atoms": {"P": [(0, 0, 0, 0), (1, 20, 0, 0)]},
        "entity_for_asym": {"P": "1"},
        "entity_sequences": {"1": seq},
        "chain_to_auth": {},
    }
    spec = {"comp_id": "LIG", "record_id": "r", "expected_heavy_atoms": 2,
            "target_sequences_by_hash": {"t": seq}}
    hit, = audit.strict_audit_hit_from_cif("1ABC", tmp_path, [spec], parsed)
    assert hit["valid"]
    assert hit["contact_positions_by_target_hash"] == {"t": [0]}
    assert [x["valid"] for x in hit["ligand_instances"]] == [True, False]
