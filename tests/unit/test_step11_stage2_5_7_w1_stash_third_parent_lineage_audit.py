import ast
import csv
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "benchmarks/docking_search_v2/step11_stage2_5_7_w1_stash_third_parent_lineage_audit.py"
EVIDENCE_DIR = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w1"
EVIDENCE_JSON = EVIDENCE_DIR / "step11_stage2_5_7_w1_stash_third_parent_lineage_audit.json"
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage2_5_7_w1_stash_third_parent_lineage_audit.md"
HASH_TABLE_CSV = EVIDENCE_DIR / "stash_third_parent_original_recovery_current_hash_table.csv"
SEMANTIC_DIFF_CSV = EVIDENCE_DIR / "stash_third_parent_semantic_diff.csv"
ISOLATED_DIR = EVIDENCE_DIR / "isolated_stash_e86c096d5_third_parent"
LOCKED_V1 = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")


def load_module(name="step11_stage2_5_7_lineage_mod"):
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def module():
    return load_module()


@pytest.fixture(scope="module")
def audit():
    return json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class TestStaticSafety:
    def test_zero_torch_import_clean(self):
        code = (
            "import importlib.util, sys\n"
            "sys.modules['torch'] = None\n"
            f"spec = importlib.util.spec_from_file_location('s257_zero_torch', {str(SCRIPT)!r})\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "assert sys.modules['torch'] is None\n"
            "print(mod.SCHEMA_ID)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(REPO),
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == (
            "betelgeuze.stage11_stage2_5_7_w1_stash_third_parent_lineage_audit/1.0.0"
        )

    def test_script_ast_only_stdlib_no_network_or_ml_imports(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert imported == {
            "__future__",
            "ast",
            "csv",
            "datetime",
            "difflib",
            "hashlib",
            "io",
            "json",
            "pathlib",
            "re",
            "subprocess",
            "textwrap",
            "tokenize",
            "typing",
        }
        forbidden = {"torch", "requests", "urllib", "http", "socket", "httpx", "openai"}
        assert imported.isdisjoint(forbidden)


class TestSemanticClassifiers:
    def test_git_blob_oid_matches_known_empty_blob(self, module):
        assert module.git_blob_oid(b"") == "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
        assert module.git_blob_oid(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"

    def test_json_metadata_changes_pass_and_numeric_tamper_fails(self, module):
        old = {
            "generated_at_utc": "2026-12-28T00:20:25Z",
            "script_sha256": "0" * 64,
            "count": 406,
            "nested": {"value": 2.5},
        }
        new = {
            "generated_at_utc": "2026-12-28T01:59:57Z",
            "script_sha256": "1" * 64,
            "count": 406,
            "nested": {"value": 2.5},
        }
        result = module.evaluate_file_semantics(
            "example.json",
            json.dumps(old, sort_keys=True).encode(),
            json.dumps(new, sort_keys=True).encode(),
            json.dumps(new, sort_keys=True).encode(),
        )
        assert result["errors"] == []
        assert result["numeric_mutations"] == 0
        assert {c["classification"] for c in result["changes"]} == {
            "TIMESTAMP_METADATA",
            "DERIVED_SHA256_METADATA",
        }
        tampered = dict(new)
        tampered["count"] = 407
        tampered_result = module.evaluate_file_semantics(
            "example.json",
            json.dumps(old, sort_keys=True).encode(),
            json.dumps(tampered, sort_keys=True).encode(),
            json.dumps(tampered, sort_keys=True).encode(),
        )
        assert tampered_result["numeric_mutations"] >= 1
        assert any("numeric leaf" in error for error in tampered_result["errors"])
        assert any(
            change["classification"] == "UNCLASSIFIED"
            for change in tampered_result["changes"]
        )

    def test_markdown_timestamp_and_hash_metadata_pass_numeric_tamper_fails(self, module):
        old = (
            "# Title\n"
            "- Generated: `2026-12-28T00:20:25Z`\n"
            "- `script_sha256`: `" + "0" * 64 + "`\n"
            "- count = 406\n"
        )
        new = (
            "# Title\n"
            "- Generated: `2026-12-28T01:59:57Z`\n"
            "- `script_sha256`: `" + "1" * 64 + "`\n"
            "- count = 406\n"
        )
        result = module.evaluate_file_semantics(
            "example.md", old.encode(), new.encode(), new.encode()
        )
        assert result["errors"] == []
        assert result["numeric_mutations"] == 0
        assert {c["classification"] for c in result["changes"]} == {
            "TIMESTAMP_METADATA",
            "DERIVED_SHA256_METADATA",
        }
        tampered = new.replace("count = 406", "count = 407")
        tampered_result = module.evaluate_file_semantics(
            "example.md", old.encode(), tampered.encode(), tampered.encode()
        )
        assert tampered_result["numeric_mutations"] >= 1
        assert any("unclassified markdown" in error for error in tampered_result["errors"])

    def test_python_dead_store_and_fstring_pass_numeric_tamper_fails(self, module):
        old = (
            "def f(chembl_1):\n"
            "    first = 1\n"
            "    gate_1 = chembl_1[\"g4_gate_result\"]\n"
            "    second = 2\n"
            "    lines = [\n"
            "        \"header\",\n"
            "        f\"- count = 406\",\n"
            "        \"footer\",\n"
            "    ]\n"
            "    return lines\n"
        )
        new = (
            "def f(chembl_1):\n"
            "    first = 1\n"
            "    second = 2\n"
            "    lines = [\n"
            "        \"header\",\n"
            "        \"- count = 406\",\n"
            "        \"footer\",\n"
            "    ]\n"
            "    return lines\n"
        )
        result = module.evaluate_file_semantics(
            "example.py", old.encode(), new.encode(), new.encode()
        )
        assert result["errors"] == []
        assert result["numeric_mutations"] == 0
        assert {c["classification"] for c in result["changes"]} == {
            "DEAD_STORE_ASSIGNMENT_REMOVAL",
            "REDUNDANT_FSTRING_PREFIX_REMOVAL",
        }
        tampered = new.replace("second = 2", "second = 3")
        tampered_result = module.evaluate_file_semantics(
            "example.py", old.encode(), tampered.encode(), tampered.encode()
        )
        assert tampered_result["numeric_mutations"] >= 1
        assert any("numeric literal" in error for error in tampered_result["errors"])

    def test_current_file_mismatch_fails_closed(self, module):
        old = b"a,b\n1,2\n"
        new = b"a,b\n1,2\n"
        result = module.evaluate_file_semantics(
            "example.csv", old, new, b"a,b\n1,3\n"
        )
        assert any("current file bytes differ" in error for error in result["errors"])
        result2 = module.evaluate_file_semantics(
            "example.json",
            b'{"a": 1}\n',
            b'{"a": 1}\n',
            b'{"a": 1}\n',
        )
        assert result2["errors"] == []


class TestCommittedStashLineageEvidence:
    def test_committed_json_schema_and_output_hashes(self, audit, module):
        assert EVIDENCE_JSON.stat().st_size < 2 * 1024 * 1024
        assert audit["schema_id"] == module.SCHEMA_ID
        assert audit["stage"] == "2.5.7"
        assert audit["task_id"] == "4"
        assert audit["branch"] == "codex/step11-s25-w1-g4"
        assert audit["script_path"] == (
            "benchmarks/docking_search_v2/step11_stage2_5_7_w1_stash_third_parent_lineage_audit.py"
        )
        assert audit["script_sha256"] == _sha256(SCRIPT)
        assert audit["head_at_generation"] == audit["head_at_generation"].strip()
        assert len(audit["head_at_generation"]) == 40
        assert audit["task_start_head"] == module.TASK_START_HEAD
        assert audit["initial_recovery_observation_state"] == "UNKNOWN"
        assert "UNKNOWN" in audit["initial_recovery_observation_statement"]
        outputs = audit["output_files_sha256"]
        assert outputs["evidence_dir"] == (
            "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w1"
        )
        assert len(outputs["files"]) == 11
        for filename, info in outputs["files"].items():
            path = EVIDENCE_DIR / filename
            assert path.is_file(), filename
            assert path.stat().st_size == info["bytes"], filename
            assert _sha256(path) == info["sha256"], filename
        assert EVIDENCE_MD.is_file()
        assert "initial_recovery_observation_state = UNKNOWN" in EVIDENCE_MD.read_text(
            encoding="utf-8"
        )

    def test_stash_provenance_and_read_only_flags(self, audit):
        stash = audit["stash_audit"]
        assert stash["stash_commit"] == (
            "e86c096d52bd83b1657dd2fb576300141cadf82e"
        )
        assert stash["stash_commit_short"] == "e86c096d5"
        assert stash["stash_commit_parents"] == [
            "ee449428fbcf4f75d89bf061da1951b8974c50d2",
            "10acc064e48c567ad2f6633d0377c0bd21afa41b",
            "2f9b3a44048d8486fa110e889039a8cde1123551",
        ]
        assert stash["stash_third_parent"] == (
            "2f9b3a44048d8486fa110e889039a8cde1123551"
        )
        assert stash["stash_third_parent_tree"] == (
            "e00940557bb3385e11579327c333acc19edaad7b"
        )
        assert stash["third_parent_tree_entry_count"] == 8
        assert stash["stash_modified_by_this_script"] is False
        assert stash["stash_objects_read_only"] is True
        assert audit["recovery_commit"] == (
            "1c67def7310a3dfc91204b12bac861970dec8e09"
        )
        assert audit["summary"]["stash_modified"] is False

    def test_hash_table_and_isolated_reconstruction_binding(self, audit, module):
        rows = audit["hash_table"]["records"]
        assert len(rows) == 8
        assert len({row["repo_relative_path"] for row in rows}) == 8
        assert audit["isolated_reconstruction"]["file_count"] == 8
        assert audit["isolated_reconstruction"]["all_files_reconstructed"] is True
        assert audit["isolated_reconstruction"]["all_sha256_match_original"] is True
        assert audit["isolated_reconstruction"]["all_git_blob_oids_match_original"] is True
        changed = [
            row["repo_relative_path"]
            for row in rows
            if row["changed_between_original_and_recovery"]
        ]
        assert changed == list(module.EXPECTED_CHANGED_PATHS)
        for row in rows:
            original = module.read_git_blob(
                row["original_third_parent_commit"], row["repo_relative_path"]
            )
            recovery = module.read_git_blob(
                audit["recovery_commit"], row["repo_relative_path"]
            )
            assert module.git_blob_oid(original) == row["original_blob_oid"]
            assert module.sha256_bytes(original) == row["original_sha256"]
            assert module.git_blob_oid(recovery) == row["recovery_blob_oid"]
            assert module.sha256_bytes(recovery) == row["recovery_sha256"]
            assert row["current_equals_recovery"] is True
            assert row["changed_between_original_and_recovery"] is (
                row["original_sha256"] != row["recovery_sha256"]
            )
            isolated_path = REPO / row["isolated_reconstruction_relative_path"]
            assert isolated_path.is_file()
            isolated_bytes = isolated_path.read_bytes()
            assert isolated_bytes == original
            assert module.sha256_bytes(isolated_bytes) == row["isolated_reconstruction_sha256"]
            assert module.git_blob_oid(isolated_bytes) == row["original_blob_oid"]
            current_bytes = (REPO / row["repo_relative_path"]).read_bytes()
            assert current_bytes == recovery
            assert module.sha256_bytes(current_bytes) == row["current_sha256"]

    def test_semantic_diff_eleven_classified_changes_and_no_numeric_mutation(self, audit):
        diff = audit["semantic_diff"]
        assert diff["changed_file_count"] == 4
        assert diff["unchanged_file_count"] == 4
        assert diff["change_count"] == 11
        assert diff["all_changes_classified_safe"] is True
        assert diff["unclassified_change_count"] == 0
        changes = diff["changes"]
        assert len(changes) == 11
        classes = [change["classification"] for change in changes]
        assert classes.count("TIMESTAMP_METADATA") == 3
        assert classes.count("DERIVED_SHA256_METADATA") == 6
        assert classes.count("DEAD_STORE_ASSIGNMENT_REMOVAL") == 1
        assert classes.count("REDUNDANT_FSTRING_PREFIX_REMOVAL") == 1
        assert all(change["invariant_safe"] is True for change in changes)
        assert all(
            change["classification"] != "UNCLASSIFIED" for change in changes
        )
        for file_summary in diff["per_file"]:
            if file_summary["original_equals_recovery"]:
                assert file_summary["change_count"] == 0
                assert file_summary["checks"]["byte_identical_original_recovery"] is True
            assert file_summary["numeric_mutations"] == 0
            assert file_summary["errors"] == []
        numeric = audit["numeric_invariance"]
        assert numeric["all_checks_passed"] is True
        assert numeric["numeric_mutations_detected"] == 0
        for file_checks in numeric["per_file"].values():
            assert file_checks["numeric_mutations"] == 0
            assert file_checks["errors"] == []

    def test_csv_artifacts_consistent_with_json(self, audit):
        hash_rows = _csv_rows(HASH_TABLE_CSV)
        assert len(hash_rows) == 8
        assert [row["repo_relative_path"] for row in hash_rows] == [
            row["repo_relative_path"] for row in audit["hash_table"]["records"]
        ]
        diff_rows = _csv_rows(SEMANTIC_DIFF_CSV)
        assert len(diff_rows) == 11
        assert [row["change_id"] for row in diff_rows] == [
            f"D{index:03d}" for index in range(1, 12)
        ]
        assert all(row["invariant_safe"] == "true" for row in diff_rows)
        assert {row["classification"] for row in diff_rows} == {
            "TIMESTAMP_METADATA",
            "DERIVED_SHA256_METADATA",
            "DEAD_STORE_ASSIGNMENT_REMOVAL",
            "REDUNDANT_FSTRING_PREFIX_REMOVAL",
        }

    def test_frozen_invariants_and_non_sealing_scope(self, audit):
        inv = audit["frozen_invariants"]
        assert inv["official_K"] == 101
        assert inv["G4_STATUS"] == "BLOCKED"
        assert inv["G6_STATUS"] == "BLOCKED"
        assert inv["R4_1_STATUS"] == "BLOCKED"
        assert inv["vault_sealed"] is False
        assert inv["STAGE2_TRAINING_AUTHORIZED"] is False
        assert inv["claim_flags"] == {
            "calibrated": False,
            "claim_safe": False,
            "product_qualified": False,
            "scientific_validity_green": False,
            "scientifically_validated": False,
        }
        scope = audit["non_sealing_zero_torch_scope"]
        assert scope["script_imports_torch"] is False
        assert scope["script_uses_network"] is False
        assert scope["docking_executed"] is False
        assert scope["model_inference_executed"] is False
        assert scope["training_executed"] is False
        assert scope["gpu_used"] is False
        assert scope["frozen_evidence_modified"] is False
        assert scope["stash_modified"] is False
        assert not LOCKED_V1.exists()
        assert inv["locked_v1_present"] is False

    def test_local_git_object_reconstruction_if_objects_present(self, module):
        probe = subprocess.run(
            ["git", "cat-file", "-e", f"{module.STASH_COMMIT}^{{commit}}"],
            cwd=str(REPO),
            check=False,
            capture_output=True,
        )
        if probe.returncode != 0:
            pytest.skip("stash commit object is not present in this checkout")
        info = module.verify_stash_provenance()
        assert info["stash_commit"] == module.STASH_COMMIT
        assert info["stash_third_parent"] == module.STASH_THIRD_PARENT
        assert info["third_parent_tree_entry_count"] == 8
        for relpath in module.EXPECTED_RELPATHS:
            original = module.read_git_blob(module.STASH_THIRD_PARENT, relpath)
            recovery = module.read_git_blob(module.RECOVERY_COMMIT, relpath)
            assert module.git_blob_oid(original) == module.EXPECTED_ORIGINAL_BLOBS[relpath]
            assert module.git_blob_oid(recovery) == module.EXPECTED_RECOVERY_BLOBS[relpath]
            assert (REPO / relpath).read_bytes() == recovery
