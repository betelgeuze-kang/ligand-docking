"""CPU-only tests for Step 11 Stage 2.5.1 W1 ChEMBL/public G4 audit."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))
import step11_stage2_5_1_w1_chembl_g4_audit as audit  # noqa: E402

EVIDENCE_DIR = BENCH_DIR / "evidence" / "step11_stage2_5_1" / "w1"
MAIN_JSON = EVIDENCE_DIR / "step11_stage2_5_1_w1_chembl_g4_audit.json"
MAIN_MD = EVIDENCE_DIR / "step11_stage2_5_1_w1_chembl_g4_audit.md"
STRICT_CSV = EVIDENCE_DIR / "step11_stage2_5_1_w1_chembl_strict_valid_records.csv"
DEDUP_CSV = EVIDENCE_DIR / "step11_stage2_5_1_w1_chembl_dedup_groups.csv"
SCREENING_CSV = EVIDENCE_DIR / "step11_stage2_5_1_w1_chembl_screening_406.csv"
ACTIVITY_CSV = (
    EVIDENCE_DIR / "step11_stage2_5_1_w1_chembl_activity_screening_2064.csv"
)
EXPOSURE_CSV = (
    EVIDENCE_DIR / "step11_stage2_5_1_w1_chembl_exposure_artifacts.csv"
)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _pdb_batch(start: int, count: int) -> list[str]:
    """Generate unique valid 4-character PDB-like tokens starting with a digit."""
    result: list[str] = []
    for value in range(start, start + count):
        number = value
        chars: list[str] = []
        for _ in range(4):
            chars.append(_ALPHABET[number % 36])
            number //= 36
        token = "".join(reversed(chars))
        assert len(token) == 4 and token[0].isdigit()
        result.append(token)
    return result


def _cif_text(
    sequence: str,
    ligand_elements: tuple[str, ...],
    *,
    comp_id: str = "LIG",
    contact: bool = True,
    altloc_split: bool = False,
) -> str:
    protein_x = 4.5 if contact else 25.0
    lines = [
        "data_TEST",
        "#",
        "loop_",
        "_entity_poly.entity_id",
        "_entity_poly.pdbx_seq_one_letter_code_can",
        "_entity_poly.pdbx_seq_one_letter_code",
        f"1 {sequence} {sequence}",
        "#",
        "loop_",
        "_atom_site.group_PDB",
        "_atom_site.id",
        "_atom_site.type_symbol",
        "_atom_site.label_atom_id",
        "_atom_site.label_alt_id",
        "_atom_site.label_comp_id",
        "_atom_site.label_asym_id",
        "_atom_site.auth_asym_id",
        "_atom_site.label_entity_id",
        "_atom_site.label_seq_id",
        "_atom_site.auth_seq_id",
        "_atom_site.pdbx_PDB_ins_code",
        "_atom_site.Cartn_x",
        "_atom_site.Cartn_y",
        "_atom_site.Cartn_z",
        "_atom_site.occupancy",
        "_atom_site.pdbx_PDB_model_num",
        (
            f"ATOM 1 C CA . ALA A A 1 1 1 ? {protein_x:.2f} 0.00 0.00 1.00 1"
        ),
    ]
    atom_id = 2
    coordinates = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    if altloc_split:
        for altloc in ("A", "B"):
            for idx, element in enumerate(ligand_elements):
                x, y, z = coordinates[idx]
                lines.append(
                    f"HETATM {atom_id} {element} {element}{idx + 1} {altloc} "
                    f"{comp_id} B B 2 10 10 ? {x:.2f} {y:.2f} {z:.2f} 1.00 1"
                )
                atom_id += 1
    else:
        for idx, element in enumerate(ligand_elements):
            x, y, z = coordinates[idx]
            lines.append(
                f"HETATM {atom_id} {element} {element}{idx + 1} . "
                f"{comp_id} B B 2 10 10 ? {x:.2f} {y:.2f} {z:.2f} 1.00 1"
            )
            atom_id += 1
    lines.append("#")
    return "\n".join(lines) + "\n"


def _write_cif_gz(path: Path, text: str) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        fh.write(text)


class TestZeroTorchAndHelpers:
    def test_import_with_torch_blocked(self):
        command = (
            "import sys; sys.modules['torch'] = None; "
            f"sys.path.insert(0, {str(BENCH_DIR)!r}); "
            "import step11_stage2_5_1_w1_chembl_g4_audit as m; "
            "assert hasattr(m, 'run_full_audit'); "
            "assert sys.modules.get('torch') is None"
        )
        proc = subprocess.run(
            [sys.executable, "-c", command],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr

    def test_formula_heavy_counts_ignore_hydrogen_and_case(self):
        counts = audit.parse_formula_heavy_counts("C19 H17 Cl N2 O5")
        assert counts == {"C": 19, "N": 2, "O": 5, "CL": 1}
        assert audit.parse_formula_heavy_counts("C2 H6") == {"C": 2}
        assert audit.parse_formula_heavy_counts("") == {}

    def test_sha_and_csv_helpers(self, tmp_path, monkeypatch):
        assert audit.sha256_text("abc") == hashlib.sha256(b"abc").hexdigest()
        payload = {"nested": [1, 2, {"x": None}]}
        written = tmp_path / "out.json"
        audit.write_json(written, payload)
        assert audit.load_json(written) == payload
        csv_path = tmp_path / "out.csv"
        rows = [
            {
                "a": 1,
                "b": [1, 2],
                "c": {"k": ["x", 3]},
            }
        ]
        audit.write_csv(csv_path, rows)
        with csv_path.open(encoding="utf-8") as fh:
            loaded = list(csv.DictReader(fh))
        assert loaded == [{"a": "1", "b": "1|2", "c": '{"k":["x",3]}'}]
        assert audit.tanimoto_from_hex("", "") == 0.0
        a = (1 << 10).to_bytes(256, "big").hex()
        b = ((1 << 10) | (1 << 20)).to_bytes(256, "big").hex()
        assert audit.tanimoto_from_hex(a, a) == 1.0
        assert audit.tanimoto_from_hex(a, b) == 0.5

    def test_altloc_selection_prefers_complete_candidate(self):
        atoms = [
            {"altloc": "A", "element": "C"},
            {"altloc": "A", "element": "O"},
            {"altloc": "B", "element": "C"},
            {"altloc": "B", "element": "O"},
        ]
        selected, label = audit.select_altloc_atoms(atoms, expected_heavy=2)
        assert label == "altloc_A"
        assert len(selected) == 2
        selected_one, label_one = audit.select_altloc_atoms(atoms[:1], expected_heavy=2)
        assert label_one == "altloc_A" and len(selected_one) == 1
        assert audit.select_altloc_atoms([], expected_heavy=2) == ([], "empty")

    @pytest.mark.parametrize(
        "raw,contract_expected,identified_expected",
        [
            (
                "Creative Commons Attribution-ShareAlike 3.0 Unported",
                False,
                True,
            ),
            ("CC BY-SA 3.0", False, True),
            ("All rights reserved.", False, False),
        ],
    )
    def test_chembl_license_is_always_contract_rejected(
        self, tmp_path, raw, contract_expected, identified_expected
    ):
        path = tmp_path / "LICENSE"
        path.write_text(raw, encoding="utf-8")
        result = audit.classify_chembl_license(path)
        assert result["license_identified_in_file"] is identified_expected
        assert result["contract_license_whitelisted"] is contract_expected


class TestConditionAndAffinityFailClosed:
    def _assay(self, ph=None, temp=None, temp_unit="degree C"):
        params = []
        if ph is not None:
            params.append(
                {
                    "standard_type": "sample_ph",
                    "standard_value": ph,
                    "standard_units": "",
                }
            )
        if temp is not None:
            params.append(
                {
                    "standard_type": "sample_temperature",
                    "standard_value": temp,
                    "standard_units": temp_unit,
                }
            )
        return {"assay_parameters": params}

    def test_conditions_contract_boundaries(self):
        ok = audit.parse_assay_conditions(self._assay(7.4, 25.0))
        assert ok["complete"] and ok["within_contract_range"]
        assert ok["ph"] == 7.4 and ok["temperature_c"] == 25.0
        for ph, temp, within in (
            (5.0, 4.0, True),
            (9.0, 45.0, True),
            (4.99, 25.0, False),
            (9.01, 25.0, False),
            (7.4, 3.9, False),
            (7.4, 45.1, False),
        ):
            parsed = audit.parse_assay_conditions(self._assay(ph, temp))
            assert parsed["complete"] is True
            assert parsed["within_contract_range"] is within
        missing = audit.parse_assay_conditions(self._assay(7.4, None))
        assert missing["complete"] is False
        assert "sample_temperature_count_0" in missing["errors"]
        wrong_unit = audit.parse_assay_conditions(
            self._assay(7.4, 25.0, temp_unit="kelvin")
        )
        assert wrong_unit["within_contract_range"] is False
        assert "unexpected_temperature_unit:kelvin" in wrong_unit["errors"]
        conflicting = audit.parse_assay_conditions(
            {
                "assay_parameters": [
                    *self._assay(7.4, 25.0)["assay_parameters"],
                    {
                        "standard_type": "sample_ph",
                        "standard_value": 8.0,
                        "standard_units": "",
                    },
                ]
            }
        )
        assert conflicting["complete"] is False
        assert "sample_ph_count_2" in conflicting["errors"]

    def test_activity_filter_reasons_fail_closed(self):
        cond_ok = {"complete": True, "within_contract_range": True}
        valid = {
            "standard_type": "Kd",
            "standard_relation": "=",
            "standard_units": "nM",
            "standard_flag": 1,
            "potential_duplicate": 0,
            "data_validity_comment": None,
            "standard_value": 12.5,
            "standard_upper_value": None,
        }
        assert audit.activity_filter_reasons(valid, "B", cond_ok) == []
        ki_valid = {**valid, "standard_type": "Ki"}
        assert audit.activity_filter_reasons(ki_valid, "B", cond_ok) == []
        assert audit.activity_filter_reasons(valid, "F", cond_ok) == [
            "assay_type_not_binding"
        ]
        assert "affinity_type_excluded:IC50" in audit.activity_filter_reasons(
            {**valid, "standard_type": "IC50"}, "B", cond_ok
        )
        assert "non_strict_relation:<" in audit.activity_filter_reasons(
            {**valid, "standard_relation": "<"}, "B", cond_ok
        )
        assert "standard_units_not_nM:uM" in audit.activity_filter_reasons(
            {**valid, "standard_units": "uM"}, "B", cond_ok
        )
        assert "standard_flag_not_1" in audit.activity_filter_reasons(
            {**valid, "standard_flag": 0}, "B", cond_ok
        )
        assert "potential_duplicate" in audit.activity_filter_reasons(
            {**valid, "potential_duplicate": 1}, "B", cond_ok
        )
        assert "data_validity_comment_present" in audit.activity_filter_reasons(
            {**valid, "data_validity_comment": "uncertain"}, "B", cond_ok
        )
        assert "standard_value_not_positive_finite" in audit.activity_filter_reasons(
            {**valid, "standard_value": 0}, "B", cond_ok
        )
        assert "standard_upper_value_present" in audit.activity_filter_reasons(
            {**valid, "standard_upper_value": 30}, "B", cond_ok
        )
        cond_out = {"complete": True, "within_contract_range": False}
        assert audit.activity_filter_reasons(valid, "B", cond_out) == [
            "conditions_outside_contract_range"
        ]


class TestSequenceAlignmentDedupAndStrict3D:
    def test_full_chain_threshold_and_contact_identity(self):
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
        assert audit.is_full_chain_hit({**hit, "qlen": 0}) is False
        assert audit.is_full_chain_hit({}) is False
        aln = {"qstart": 10, "qaln": "ACX-DE", "taln": "ACCDDE", "alnlen": 6}
        assert audit.qaln_contact_identity(aln, [9, 10, 11, 12, 13]) == pytest.approx(
            4 / 5
        )
        assert audit.qaln_contact_identity(aln, []) == 0.0
        assert audit.qaln_contact_identity({**aln, "alnlen": 5}, [10]) == 0.0

    def test_sequence_matching_and_coordinate_mapping(self):
        target = (
            "MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQAPILSRVGDGTQDNLSGAEKAVQVK"
            "VKALPDAQFEVVHSLAKWKRQTLGQHDFSAGEGLYTHMKALRPDEDRLSPLHSVYVDQW"
            "DWERVMGDGERQFSTLKSTVEAIWAGIKATEAAVSEEFGLAPFLPDQIHFVHSQELLSR"
        )
        thash = audit.sha256_text(target)
        exact = audit.match_entity_sequence_to_targets(target, {"t": target})
        assert exact and exact[0]["match_kind"] == "exact"
        sub = target[4:34]
        matched = audit.match_entity_sequence_to_targets(sub, {thash: target})
        assert len(matched) == 1
        assert matched[0]["match_kind"] == "pdb_substring_of_target"
        assert matched[0]["offset"] == 4
        assert audit.map_entity_contact_indices_to_target([0, 3, 9999], matched[0]) == [
            4,
            7,
        ]
        assert audit.map_entity_contact_indices_to_target([0, 3], exact[0]) == [0, 3]
        long_entity = "GG" + target + "GG"
        match_long = audit.match_entity_sequence_to_targets(
            long_entity, {thash: target}
        )
        assert match_long and match_long[0]["match_kind"] == "target_substring_of_pdb"
        assert audit.map_entity_contact_indices_to_target([2, 5], match_long[0]) == [
            0,
            3,
        ]
        assert audit.match_entity_sequence_to_targets("ACDEFGHIKL", {thash: target}) == []
        repeated = "ACDEFGHIKL" * 4
        assert (
            audit.match_entity_sequence_to_targets("ACDEFGHIKL" * 2, {"r": repeated})
            == []
        )
        with pytest.raises(ValueError):
            audit.map_entity_contact_indices_to_target(
                [1], {"match_kind": "bogus"}
            )

    def test_dedup_conflict_median_and_split_determinism(self):
        def rec(rid, value, assay_type="Ki"):
            return {
                "activity_id": rid,
                "record_id": f"R{rid}",
                "target_sequence_sha256": "tseq",
                "ligand_inchikey": "IK",
                "assay_type": assay_type,
                "value_nm": value,
                "target_chembl_id": "CHEMBL1",
                "assay_chembl_id": "A1",
                "document_chembl_id": "D1",
                "ph": 7.4,
                "temperature_c": 25.0,
                "standard_type": assay_type,
                "chem_comp_ids": ["LIG"],
                "strict_3d_valid_pdb_ids": ["1ABC"],
                "strict_3d_valid_hit_count": 1,
                "strict_3d_contact_positions": [0],
            }

        kept = audit.dedup_chembl_groups([rec(1, 1.0), rec(2, 2.0)])
        assert kept["kept_groups"] == 1 and kept["conflict_groups"] == 0
        assert kept["groups"][0]["median_nM"] == pytest.approx(math.sqrt(2.0))
        conflict = audit.dedup_chembl_groups([rec(1, 1.0), rec(2, 100.0)])
        assert conflict["kept_groups"] == 0 and conflict["conflict_groups"] == 1
        assert conflict["conflicts"][0]["status"] == "conflict_dropped"
        split = audit.assign_splits_diagnostic(
            ["i1", "i2", "i3", "i4"], {"i1": "c1", "i2": "c1", "i3": "c2", "i4": "c2"}
        )
        assert split["target_counts"] == {
            "train": 2,
            "dev": 0,
            "calibration": 0,
            "independent_eval": 2,
        }
        assert split["item_to_split"]["i1"] == split["item_to_split"]["i2"]
        assert split["item_to_split"]["i3"] == split["item_to_split"]["i4"]
        with pytest.raises(ValueError):
            audit.dedup_chembl_groups([rec(1, 1.0, assay_type="IC50")])

    def test_synthetic_strict_3d_valid_and_formula_mismatch_fail_closed(self, tmp_path):
        sequence = "ACDEFGHIKLMNPQRSTVWY"
        seq_hash = audit.sha256_text(sequence)
        ligand_ik = "AAAA-BBBB-CCCC-DDDD"
        cifs = tmp_path / "cif"
        cifs.mkdir()
        _write_cif_gz(cifs / "1ABC.cif.gz", _cif_text(sequence, ("C", "C", "O")))
        record = {
            "activity_id": 1,
            "record_id": "R1",
            "target_chembl_id": "CHEMBL1",
            "target_sequence_sha256": seq_hash,
            "ligand_inchikey": ligand_ik,
        }
        target_sequences = {
            "CHEMBL1": {"sequence": sequence, "sequence_sha256": seq_hash}
        }
        mapping = {
            "mapping": {
                ligand_ik: {"chem_comp_ids": ["LIG"], "pdb_ids": ["1ABC"]}
            }
        }
        metadata = {
            "LIG": {"formula": "C2 H5 O", "inchikey": ligand_ik}
        }
        valid = audit.audit_strict_3d_candidates(
            [record], target_sequences, cifs, mapping, metadata
        )
        assert valid["valid_record_count"] == 1
        assert valid["valid_pdb_ids"] == ["1ABC"]
        assert valid["records"][0]["strict_3d_contact_positions"] == [0]

        mismatch = audit.audit_strict_3d_candidates(
            [record],
            target_sequences,
            cifs,
            mapping,
            {"LIG": {"formula": "C2 H5 N", "inchikey": ligand_ik}},
        )
        assert mismatch["valid_record_count"] == 0
        assert "ligand_element_composition_mismatch" in (
            mismatch["records"][0]["strict_3d_reason_summary"]
        )

        missing = audit.audit_strict_3d_candidates(
            [record], target_sequences, tmp_path / "empty", mapping, metadata
        )
        assert missing["valid_record_count"] == 0
        assert missing["parse_errors"] == {"1ABC": "cif_missing"}

        wrong_target = audit.audit_strict_3d_candidates(
            [record],
            {"CHEMBL1": {"sequence": "W" * 30, "sequence_sha256": audit.sha256_text("W" * 30)}},
            cifs,
            mapping,
            metadata,
        )
        assert wrong_target["valid_record_count"] == 0
        assert "no_target_sequence_match_in_cif" in (
            wrong_target["records"][0]["strict_3d_reason_summary"]
        )

        no_contact = audit.audit_strict_3d_candidates(
            [record],
            target_sequences,
            cifs,
            mapping,
            metadata,
        )
        # Rebuild one CIF with ligand far from the polymer to reject contact.
        _write_cif_gz(
            cifs / "1ABC.cif.gz",
            _cif_text(sequence, ("C", "C", "O"), contact=False),
        )
        far = audit.audit_strict_3d_candidates(
            [record], target_sequences, cifs, mapping, metadata
        )
        assert no_contact["valid_record_count"] == 1
        assert far["valid_record_count"] == 0
        assert "no_ligand_contacting_chain_sequence_match" in (
            far["records"][0]["strict_3d_reason_summary"]
        )

    def test_altloc_cif_copy_is_parsed_and_validated(self, tmp_path):
        sequence = "ACDEFGHIKLMNPQRSTVWY"
        seq_hash = audit.sha256_text(sequence)
        ligand_ik = "AAAA-BBBB-CCCC-DDDD"
        cifs = tmp_path / "cif"
        cifs.mkdir()
        _write_cif_gz(
            cifs / "1ABC.cif.gz",
            _cif_text(sequence, ("C", "C", "O"), altloc_split=True),
        )
        record = {
            "activity_id": 1,
            "record_id": "R1",
            "target_chembl_id": "CHEMBL1",
            "target_sequence_sha256": seq_hash,
            "ligand_inchikey": ligand_ik,
        }
        result = audit.audit_strict_3d_candidates(
            [record],
            {"CHEMBL1": {"sequence": sequence, "sequence_sha256": seq_hash}},
            cifs,
            {"mapping": {ligand_ik: {"chem_comp_ids": ["LIG"], "pdb_ids": ["1ABC"]}}},
            {"LIG": {"formula": "C2 H5 O", "inchikey": ligand_ik}},
        )
        assert result["valid_record_count"] == 1
        hit = result["records"][0]["strict_3d_valid_hits"][0]
        assert hit["label_altloc"] in {"altloc_A", "altloc_B"}
        assert hit["ligand_formula_matches_chemcomp"] is True


class TestSyntheticExposureFailClosed:
    def _prepare(
        self,
        tmp_path,
        monkeypatch,
        *,
        injected: bool,
        locked_present: bool = False,
    ):
        train_exposed = "9TRA"
        eval_exposed = "9EVA"
        training = [train_exposed] + _pdb_batch(1, 4268)
        canonical_unique = [eval_exposed] + _pdb_batch(5000, 814)
        scope = [train_exposed, eval_exposed] + _pdb_batch(7000, 21546)
        clean_valid = _pdb_batch(40000, 18)
        clean_mapped = _pdb_batch(40000, 174)
        if injected:
            valid = sorted([train_exposed, eval_exposed] + _pdb_batch(40000, 16))
            mapped = sorted(
                set(_pdb_batch(40000, 172)) | {train_exposed, eval_exposed}
            )
        else:
            valid = clean_valid
            mapped = clean_mapped
        assert len(training) == 4269 and len(set(training)) == 4269
        assert len(canonical_unique) == 815 and len(set(canonical_unique)) == 815
        assert len(scope) == 21548 and len(set(scope)) == 21548
        assert len(valid) == 18 and len(mapped) == 174

        canonical_cases = [{"pdb_id": pdb} for pdb in canonical_unique]
        canonical_cases.extend(
            {
                "pdb_id": canonical_unique[idx],
                "case_id": f"duplicate_{idx}",
            }
            for idx in range(85)
        )
        assert len(canonical_cases) == 900

        train_path = tmp_path / "train_manifest.json"
        canon_path = tmp_path / "canonical_cases.json"
        scope_path = tmp_path / "part_b_scope.json"
        train_path.write_text(
            json.dumps({"total": 4269, "cases": [{"pdb_id": p} for p in training]}),
            encoding="utf-8",
        )
        canon_path.write_text(
            json.dumps({"cases": canonical_cases}), encoding="utf-8"
        )
        scope_path.write_text(
            json.dumps({"strict_current_g4_scope": {"pdb_ids": scope}}),
            encoding="utf-8",
        )
        monkeypatch.setattr(audit, "TRAIN_MANIFEST_PATH", train_path)
        monkeypatch.setattr(audit, "CANONICAL_CASES_PATH", canon_path)
        monkeypatch.setattr(audit, "PART_B_SCOPE_PATH", scope_path)

        scratch = tmp_path / "scratch"
        (scratch / "step4_r3").mkdir(parents=True)
        (scratch / "step4_r3" / "docked_r3_w0.jsonl").write_text(
            json.dumps({"target_pdb_id": train_exposed}) + "\n", encoding="utf-8"
        )
        repo = tmp_path / "repo"
        evidence = repo / "benchmarks" / "docking_search_v2" / "evidence"
        evidence.mkdir(parents=True)
        (evidence / "docking_scores.json").write_text(
            json.dumps({"results": [{"pdb_id": train_exposed}]}), encoding="utf-8"
        )
        locked = tmp_path / "locked_v1"
        if locked_present:
            locked.mkdir()
        result = audit.scan_exposure_history(
            set(valid),
            set(mapped),
            scratch_root=scratch,
            locked_v1_path=locked,
            repo_root=repo,
        )
        return result, (train_exposed, eval_exposed), valid, mapped

    def test_clean_synthetic_sets_report_zero_exposure(self, tmp_path, monkeypatch):
        result, _exposed, _valid, _mapped = self._prepare(
            tmp_path, monkeypatch, injected=False
        )
        assert result["checks_passed"] is True
        assert result["errors"] == []
        summary = result["valid_3d_pdb_exposure_summary"]
        assert summary["candidate_pdb_count"] == 18
        assert summary["training_manifest_overlap_count"] == 0
        assert summary["eval_canonical_overlap_count"] == 0
        assert summary["strict_prior_g4_scope_overlap_count"] == 0
        assert summary["historical_scratch_hit_count"] == 0
        assert summary["repo_evidence_raw_hit_count"] == 0
        assert summary["repo_evidence_structured_hit_count"] == 0
        assert summary["locked_v1_sealed_eval_overlap_count"] == 0
        assert summary["historical_docking_exposure_present"] is False
        assert summary["any_historical_exposure"] is False
        assert result["locked_v1_present"] is False
        assert result["sealed_evaluation_exposure"] == "NONE_LOCKED_V1_ABSENT"

    def test_injected_training_or_eval_pdb_is_reported_nonzero(
        self, tmp_path, monkeypatch
    ):
        result, (train_exposed, eval_exposed), _valid, _mapped = self._prepare(
            tmp_path, monkeypatch, injected=True
        )
        assert result["checks_passed"] is True
        summary = result["valid_3d_pdb_exposure_summary"]
        assert summary["training_manifest_overlap_count"] == 1
        assert summary["training_manifest_overlap_pdbs"] == [train_exposed]
        assert summary["eval_canonical_overlap_count"] == 1
        assert summary["eval_canonical_overlap_pdbs"] == [eval_exposed]
        assert summary["strict_prior_g4_scope_overlap_count"] == 2
        assert summary["prior_cohort_union_overlap_count"] == 2
        assert summary["prior_cohort_union_overlap_pdbs"] == sorted(
            [train_exposed, eval_exposed]
        )
        assert summary["historical_scratch_hit_count"] == 1
        assert summary["historical_scratch_hit_pdbs"] == [train_exposed]
        assert summary["repo_evidence_raw_hit_count"] == 1
        assert summary["repo_evidence_structured_hit_count"] == 1
        assert summary["historical_docking_exposure_present"] is True
        assert summary["any_historical_exposure"] is True
        mapped_summary = result["mapped_pdb_exposure_summary"]
        assert mapped_summary["training_manifest_overlap_count"] == 1
        assert mapped_summary["eval_canonical_overlap_count"] == 1
        row = next(
            item
            for item in result["per_valid_pdb_exposure"]
            if item["pdb_id"] == train_exposed
        )
        assert row["in_training_manifest"] is True
        assert row["in_eval_canonical"] is False
        assert row["in_strict_prior_g4_scope"] is True
        assert row["in_historical_scratch_artifacts"] is True
        assert row["in_repo_evidence_structured"] is True
        eval_row = next(
            item
            for item in result["per_valid_pdb_exposure"]
            if item["pdb_id"] == eval_exposed
        )
        assert eval_row["in_training_manifest"] is False
        assert eval_row["in_eval_canonical"] is True
        assert eval_row["in_strict_prior_g4_scope"] is True
        assert eval_row["in_historical_scratch_artifacts"] is False
        assert eval_row["in_repo_evidence_structured"] is False

    def test_locked_v1_presence_fails_closed_unknown(self, tmp_path, monkeypatch):
        result, _exposed, _valid, _mapped = self._prepare(
            tmp_path, monkeypatch, injected=False, locked_present=True
        )
        assert result["checks_passed"] is False
        assert result["errors"] == ["exposure_check_failed:locked_v1_absent"]
        assert result["locked_v1_present"] is True
        assert result["sealed_evaluation_exposure"] == "UNKNOWN_LOCKED_V1_PRESENT"
        summary = result["valid_3d_pdb_exposure_summary"]
        assert summary["locked_v1_present"] is True
        assert summary["locked_v1_sealed_eval_overlap_count"] is None
        assert summary["sealed_evaluation_exposure_count"] is None
        assert summary["any_historical_exposure"] is True

    def test_artifact_scanner_distinguishes_structured_and_raw(self, tmp_path):
        structured = tmp_path / "structured.json"
        structured.write_text(
            json.dumps({"pdb_ids": ["7abc"], "case_id": "8xyz_A"}),
            encoding="utf-8",
        )
        targets = {"candidates": {"7ABC", "8XYZ", "9ZZZ"}}
        scan = audit._scan_artifact_file(structured, targets)
        assert scan["hits_by_candidate_set"]["candidates"] == ["7ABC", "8XYZ"]
        assert scan["cited_by_candidate_set"]["candidates"] == ["7ABC", "8XYZ"]
        assert scan["sha256"] == _sha256(structured)
        raw = tmp_path / "raw.txt"
        raw.write_text("unrelated 9zzz token", encoding="utf-8")
        with_raw = audit._scan_artifact_file(raw, targets)
        without_raw = audit._scan_artifact_file(raw, targets, scan_raw_tokens=False)
        assert with_raw["hits_by_candidate_set"]["candidates"] == ["9ZZZ"]
        assert without_raw["hits_by_candidate_set"]["candidates"] == []
        assert with_raw["cited_by_candidate_set"]["candidates"] == []


class TestCommittedEvidence:
    @pytest.fixture(scope="class")
    def evidence(self) -> dict:
        return json.loads(MAIN_JSON.read_text(encoding="utf-8"))

    def test_all_committed_files_exist_and_size_under_limit(self):
        files = [
            MAIN_JSON,
            MAIN_MD,
            STRICT_CSV,
            DEDUP_CSV,
            SCREENING_CSV,
            ACTIVITY_CSV,
            EXPOSURE_CSV,
        ]
        total = 0
        for path in files:
            assert path.is_file(), path
            total += path.stat().st_size
        assert total < 2 * 1024 * 1024
        evidence = json.loads(MAIN_JSON.read_text(encoding="utf-8"))
        for name in evidence["output_files"]:
            assert (EVIDENCE_DIR / name).is_file()

    def test_gate_claim_flags_and_non_sealing(self, evidence):
        gate = evidence["g4_gate_result"]
        assert evidence["audit_status"] == "READY_FOR_CENTRAL_REVIEW"
        assert gate["G4_STATUS"] == "BLOCKED"
        assert gate["G4_TIER_A_STRICT_PASS"] is False
        assert gate["min_eval_n_official_floor"] == 200
        assert gate["baseline_tier_a_eval_counts"] == {"Kd": 0, "Ki": 2}
        assert gate["newly_eligible_tier_a_eval_group_count"] == 0
        assert gate["combined_contract_eligible_tier_a_eval_counts"] == {
            "Kd": 0,
            "Ki": 2,
        }
        assert gate["max_tier_a_eval_count"] == 2
        assert gate["deficit_to_min_eval_n_for_max_assay"] == 198
        assert gate["chembl_contract_license_eligible"] is False
        assert gate["chembl_diagnostic_clean_group_count"] == 0
        assert gate["promotion_authorized"] is False
        assert gate["sealing_authorized"] is False
        assert gate["training_authorized"] is False
        assert all(value is False for value in gate["claim_flags"].values())
        assert all(value is False for value in evidence["claim_flags"].values())
        non_sealing = evidence["non_sealing_zero_torch_zero_network"]
        assert non_sealing["locked_v1_present"] is False
        assert non_sealing["training_executed"] is False
        assert non_sealing["docking_executed"] is False
        assert non_sealing["model_inference_executed"] is False
        assert non_sealing["gpu_used"] is False
        assert non_sealing["network_used_during_audit"] is False
        assert non_sealing["torch_imported"] is False
        assert evidence["critical_checks_passed"] is True
        assert evidence["errors"] == []
        assert all(evidence["critical_checks"].values())

    def test_contract_hashes_and_whitelist(self, evidence):
        contract = evidence["g4_contract_and_baseline"]
        allowed = contract["license_whitelist_allowed"]
        assert "BindingDB_direct" in allowed
        assert "RCSB_PDB" in allowed
        assert "ChEMBL" not in allowed
        assert "ChEMBL" in contract["license_whitelist_rejected"]
        assert contract["contract_sha256"] == _sha256(audit.CONTRACT_PATH)
        assert contract["old_baseline_evidence_sha256"] == _sha256(
            audit.OLD_EVIDENCE_JSON
        )
        assert contract["baseline_checks_passed"] is True
        additional = evidence["additional_public_source_audit"]
        assert additional["chembl"]["contract_eligible"] is False
        assert additional["rcsb_pdb"]["provides_affinity_measurements"] is False
        assert additional["additional_whitelisted_public_affinity_sources_added"] == []
        assert (
            additional["verdict"]
            == "NO_ADDITIONAL_CONTRACT_ELIGIBLE_PUBLIC_AFFINITY_SOURCE_AVAILABLE_"
            "UNDER_FROZEN_WHITELIST"
        )

    def test_chembl_extraction_strict3d_dedup_and_leakage(self, evidence):
        source = evidence["chembl_source_and_provenance"]
        assert source["status"]["chembl_db_version"] == "ChEMBL_37"
        assert source["license"]["contract_license_whitelisted"] is False
        assert source["activity_audit"]["activities_parsed_total"] == 2064
        assert source["activity_audit"]["accepted_standard_type_counts"] == {
            "Kd": 406
        }
        assert len(source["source_files"]) == 7
        assert source["raw_checks_passed"] is True
        strict = evidence["strict_3d_ligand_target_audit"]
        assert strict["valid_record_count"] == 37
        assert strict["invalid_record_count"] == 369
        assert strict["valid_pdb_count"] == 18
        assert strict["valid_ligand_inchikey_count"] == 18
        assert strict["audited_pdb_count"] == 174
        assert strict["parse_errors"] == {}
        dedup = evidence["dedup_and_conflicts"]
        assert dedup["input_records"] == 37
        assert dedup["unique_groups"] == 18
        assert dedup["kept_groups"] == 15
        assert dedup["conflict_groups"] == 3
        assert [c["ligand_inchikey"] for c in dedup["conflicts"]] == [
            "LSNAMSAWSQUHGB-UHFFFAOYSA-N",
            "PLXOQMHGHDZMSX-AWEZNQCLSA-N",
            "VXONTEUOQXFJJS-UHFFFAOYSA-N",
        ]
        leakage = evidence["leakage_audit_for_chembl_groups"]
        assert leakage["clean_group_count"] == 0
        assert leakage["all_groups_flagged"] is True
        assert leakage["flag_counts"]["binding_site_sequence_identity_ge_0.40"] >= 15
        assert (
            leakage["flag_counts"][
                "lit_pcba_ligand_scan_not_executed_for_new_chembl_ligand"
            ]
            == 15
        )

    def test_exposure_counts_and_fail_closed_locked_absence(self, evidence):
        exposure = evidence["exposure_audit"]
        assert exposure["checks_passed"] is True
        assert exposure["locked_v1_present"] is False
        assert exposure["sealed_evaluation_exposure"] == "NONE_LOCKED_V1_ABSENT"
        assert all(exposure["checks"].values())
        valid = exposure["valid_3d_pdb_exposure_summary"]
        assert valid["candidate_pdb_count"] == 18
        assert valid["training_manifest_overlap_count"] == 0
        assert valid["eval_canonical_overlap_count"] == 1
        assert valid["eval_canonical_overlap_pdbs"] == ["2BSM"]
        assert valid["strict_prior_g4_scope_overlap_pdbs"] == [
            "1LQD",
            "1NFY",
            "2BSM",
        ]
        assert valid["historical_scratch_hit_count"] == 1
        assert valid["locked_v1_sealed_eval_overlap_count"] == 0
        assert valid["any_historical_exposure"] is True
        assert len(exposure["per_valid_pdb_exposure"]) == 18
        mapped = exposure["mapped_pdb_exposure_summary"]
        assert mapped["candidate_pdb_count"] == 174
        assert mapped["training_manifest_overlap_count"] == 0
        assert mapped["eval_canonical_overlap_pdbs"] == [
            "2BSM",
            "2V7A",
            "2WTV",
            "3E5A",
            "9TM5",
            "9TN5",
        ]
        assert mapped["strict_prior_g4_scope_overlap_count"] == 49
        artifacts = exposure["scratch_artifacts"] + exposure["repo_artifacts"]
        assert len(artifacts) == 203
        for artifact in artifacts:
            assert len(artifact["sha256"]) == 64
            assert artifact["bytes"] >= 0
            assert set(artifact["hits_by_candidate_set"]) == {
                "valid_3d_pdbs",
                "mapped_pdbs",
            }

    def test_csv_files_are_consistent_with_json(self, evidence):
        expected = {
            STRICT_CSV: (37, 20),
            DEDUP_CSV: (18, 13),
            SCREENING_CSV: (406, 19),
            ACTIVITY_CSV: (2064, 26),
            EXPOSURE_CSV: (203, 8),
        }
        for path, (row_count, column_count) in expected.items():
            with path.open(encoding="utf-8", newline="") as fh:
                reader = csv.reader(fh)
                header = next(reader)
                rows = list(reader)
            assert len(header) == column_count, path
            assert len(rows) == row_count, path
            assert all(len(row) == len(header) for row in rows), path
        with ACTIVITY_CSV.open(encoding="utf-8", newline="") as fh:
            activity_rows = list(csv.DictReader(fh))
        accepted = [r for r in activity_rows if r["passes_strict_filter"] == "true"]
        assert len(accepted) == 406
        excluded = len(activity_rows) - len(accepted)
        assert excluded == 1658
        with DEDUP_CSV.open(encoding="utf-8", newline="") as fh:
            dedup_rows = list(csv.DictReader(fh))
        statuses = [r["status"] for r in dedup_rows]
        assert statuses.count("kept") == 15
        assert statuses.count("conflict_dropped") == 3
        with STRICT_CSV.open(encoding="utf-8", newline="") as fh:
            strict_rows = list(csv.DictReader(fh))
        assert {r["target_chembl_id"] for r in strict_rows} == {
            "CHEMBL244",
            "CHEMBL3880",
        }
        assert len(evidence["strict_3d_ligand_target_audit"]["valid_record_ids"]) == 37

    def test_markdown_mentions_gate_and_limitations(self):
        text = MAIN_MD.read_text(encoding="utf-8")
        for needle in (
            "BLOCKED",
            "Ki=2",
            "Kd=0",
            "deficit",
            "198",
            "37",
            "18",
            "15",
            "3",
            "ChEMBL",
            "CC BY-SA 3.0",
            "2BSM",
            "locked_v1",
            "Additional public source admission audit",
        ):
            assert needle in text, needle

    def test_committed_evidence_matches_local_chembl_source_digests(self, evidence):
        chembl_dir = audit.DEFAULT_WORK_DIR / "chembl"
        if not chembl_dir.is_dir():
            pytest.skip("local Stage 2.5.1 ChEMBL cache absent")
        source_files = evidence["chembl_source_and_provenance"]["source_files"]
        for filename, meta in source_files.items():
            path = Path(meta["path"])
            if not path.is_file():
                pytest.skip(f"local source file absent: {filename}")
            assert Path(meta["path"]).name == filename
            assert path.stat().st_size == meta["bytes"]
            assert _sha256(path) == meta["sha256"]



def test_shared_atoms_belong_to_each_alternate():
    shared = [{"altloc": ".", "element": "C"}, {"altloc": "", "element": "C"}]
    atoms = shared + [{"altloc": alt, "element": "O"} for alt in ("A", "B")]
    assert audit.select_altloc_atoms(atoms, 3) == (shared + [atoms[2]], "altloc_A")
    assert audit.select_altloc_atoms(atoms, 2) == (shared + [atoms[2]], "altloc_A")
