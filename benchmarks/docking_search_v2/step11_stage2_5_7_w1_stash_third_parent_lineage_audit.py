#!/usr/bin/env python3
"""Stage 2.5.7 W1 task 4: isolated stash third-parent lineage and numeric audit.

Deterministic, stdlib-only, zero-network (read-only local git object reads only),
zero-torch audit.  It reconstructs the eight Stage 2.5.5 W1 files from the
third parent of stash commit e86c096d5 via ``git show`` into a new isolated
directory, records original/recovery/current git blob OIDs and SHA-256 hashes,
classifies every textual change between the stash third parent and recovery
commit 1c67def73, and fails closed if any unclassified or numeric change is
encountered.  It never modifies the stash, frozen evidence, or production code.
"""

from __future__ import annotations

import ast
import csv
import difflib
import hashlib
import io
import json
import re
import subprocess
import textwrap
import tokenize
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w1"
ISOLATED_DIR_NAME = "isolated_stash_e86c096d5_third_parent"
LOCKED_V1 = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")

BRANCH = "codex/step11-s25-w1-g4"
TASK_START_HEAD = "e13237da390345bd036bb4d7e83cf05d351318ce"
STASH_COMMIT = "e86c096d52bd83b1657dd2fb576300141cadf82e"
STASH_FIRST_PARENT = "ee449428fbcf4f75d89bf061da1951b8974c50d2"
STASH_INDEX_PARENT = "10acc064e48c567ad2f6633d0377c0bd21afa41b"
STASH_THIRD_PARENT = "2f9b3a44048d8486fa110e889039a8cde1123551"
STASH_THIRD_PARENT_TREE = "e00940557bb3385e11579327c333acc19edaad7b"
RECOVERY_COMMIT = "1c67def7310a3dfc91204b12bac861970dec8e09"

SCHEMA_ID = "betelgeuze.stage11_stage2_5_7_w1_stash_third_parent_lineage_audit/1.0.0"
OUTPUT_JSON = "step11_stage2_5_7_w1_stash_third_parent_lineage_audit.json"
OUTPUT_MD = "step11_stage2_5_7_w1_stash_third_parent_lineage_audit.md"
OUTPUT_HASH_TABLE_CSV = "stash_third_parent_original_recovery_current_hash_table.csv"
OUTPUT_SEMANTIC_DIFF_CSV = "stash_third_parent_semantic_diff.csv"

EXPECTED_RELPATHS = (
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_additional_access_attempts.csv",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_denominator_ledger.csv",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_source_strategy.csv",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_two_row_evidence.csv",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_contract_change_proposal.md",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_p0_p1_followup_audit.json",
    "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_p0_p1_followup_audit.md",
    "benchmarks/docking_search_v2/step11_stage2_5_5_w1_p0_p1_followup_audit.py",
)

EXPECTED_ORIGINAL_BLOBS = {
    EXPECTED_RELPATHS[0]: "67caacc2dbee50c98f6808f8caf7dff6d44196ac",
    EXPECTED_RELPATHS[1]: "56636d57822860181372a90b6282eae048a56ac1",
    EXPECTED_RELPATHS[2]: "e28425ca1708b085e5f5d6fe8d7d395909906cb9",
    EXPECTED_RELPATHS[3]: "b6dd05350a562e9128daa01209bcecbaa2d83947",
    EXPECTED_RELPATHS[4]: "615426ed7610e22badecf8e39e5087f5346c0544",
    EXPECTED_RELPATHS[5]: "0eaa2f9a8f7dd7f606af3a18919045db3a077067",
    EXPECTED_RELPATHS[6]: "3350cabee0189873a0996a1037393ae468b6e4bc",
    EXPECTED_RELPATHS[7]: "b8a4a09c17adb2c489153d6df64f41ee91dd101e",
}

EXPECTED_RECOVERY_BLOBS = {
    EXPECTED_RELPATHS[0]: "67caacc2dbee50c98f6808f8caf7dff6d44196ac",
    EXPECTED_RELPATHS[1]: "56636d57822860181372a90b6282eae048a56ac1",
    EXPECTED_RELPATHS[2]: "e28425ca1708b085e5f5d6fe8d7d395909906cb9",
    EXPECTED_RELPATHS[3]: "b6dd05350a562e9128daa01209bcecbaa2d83947",
    EXPECTED_RELPATHS[4]: "375c78150c9259b6ee1e2e862cea5230a1e9aedd",
    EXPECTED_RELPATHS[5]: "9b9d8e78a925d21a2471cf2db64092f44d6f42c8",
    EXPECTED_RELPATHS[6]: "7f9f728f4eae5914a72b4e7d4f8b4544ae7b758a",
    EXPECTED_RELPATHS[7]: "ee61e1bc28c0d6ba1460c1a1cc99a3f857e04428",
}

EXPECTED_CHANGED_PATHS = (
    EXPECTED_RELPATHS[4],
    EXPECTED_RELPATHS[5],
    EXPECTED_RELPATHS[6],
    EXPECTED_RELPATHS[7],
)

TIMESTAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
HEX64_RE = re.compile(r"\b[0-9a-f]{64}\b")
METADATA_PLACEHOLDER = "<METADATA>"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_blob_oid(data: bytes) -> str:
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def run_git_read_only(*args: str) -> bytes:
    """Run a read-only local git command and return raw stdout bytes."""
    proc = subprocess.run(
        ["git", *args],
        cwd=str(REPO_ROOT),
        check=False,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed ({proc.returncode}): "
            f"{proc.stderr.decode('utf-8', errors='replace')}"
        )
    return proc.stdout


def read_git_blob(treeish: str, relpath: str) -> bytes:
    return run_git_read_only("show", f"{treeish}:{relpath}")


def list_tree_blobs(treeish: str) -> list[dict[str, str]]:
    raw = run_git_read_only("ls-tree", "-r", "-z", treeish)
    entries: list[dict[str, str]] = []
    for chunk in raw.split(b"\0"):
        if not chunk:
            continue
        meta, path_bytes = chunk.split(b"\t", 1)
        mode, obj_type, oid = meta.decode("ascii").split(" ")
        entries.append(
            {
                "mode": mode,
                "type": obj_type,
                "oid": oid,
                "path": path_bytes.decode("utf-8"),
            }
        )
    return sorted(entries, key=lambda entry: entry["path"])


def verify_stash_provenance() -> dict[str, Any]:
    parents_raw = run_git_read_only(
        "show", "-s", "--format=%P", STASH_COMMIT
    ).decode("ascii").strip()
    parents = parents_raw.split()
    expected_parents = [
        STASH_FIRST_PARENT,
        STASH_INDEX_PARENT,
        STASH_THIRD_PARENT,
    ]
    if parents != expected_parents:
        raise ValueError(
            f"unexpected stash parents: {parents!r} != {expected_parents!r}"
        )
    observed_stash = run_git_read_only("rev-parse", STASH_COMMIT).decode("ascii").strip()
    if observed_stash != STASH_COMMIT:
        raise ValueError("stash commit rev-parse mismatch")
    third_parent_type = run_git_read_only(
        "cat-file", "-t", STASH_THIRD_PARENT
    ).decode("ascii").strip()
    if third_parent_type != "commit":
        raise ValueError(f"stash third parent is not a commit: {third_parent_type!r}")
    third_parent_tree = run_git_read_only(
        "rev-parse", f"{STASH_THIRD_PARENT}^{{tree}}"
    ).decode("ascii").strip()
    if third_parent_tree != STASH_THIRD_PARENT_TREE:
        raise ValueError("stash third-parent tree differs from expected")
    entries = list_tree_blobs(STASH_THIRD_PARENT)
    paths = [entry["path"] for entry in entries]
    if paths != list(EXPECTED_RELPATHS):
        raise ValueError("stash third-parent file set differs from expected 8 files")
    if any(entry["type"] != "blob" for entry in entries):
        raise ValueError("stash third-parent contains non-blob entry")
    if any(entry["oid"] != EXPECTED_ORIGINAL_BLOBS[entry["path"]] for entry in entries):
        raise ValueError("stash third-parent blob OID differs from expected")
    stash_ref_proc = subprocess.run(
        ["git", "rev-parse", "--verify", "refs/stash"],
        cwd=str(REPO_ROOT),
        check=False,
        capture_output=True,
        text=True,
    )
    stash_ref_value = stash_ref_proc.stdout.strip() if stash_ref_proc.returncode == 0 else ""
    return {
        "stash_commit": STASH_COMMIT,
        "stash_commit_short": "e86c096d5",
        "stash_commit_parents": parents,
        "stash_first_parent": STASH_FIRST_PARENT,
        "stash_index_parent": STASH_INDEX_PARENT,
        "stash_third_parent": STASH_THIRD_PARENT,
        "stash_third_parent_tree": STASH_THIRD_PARENT_TREE,
        "stash_ref_value": stash_ref_value,
        "stash_ref_matches_stash_commit": stash_ref_value == STASH_COMMIT,
        "stash_commit_message_subject": run_git_read_only(
            "show", "-s", "--format=%s", STASH_COMMIT
        ).decode("utf-8").strip(),
        "stash_modified_by_this_script": False,
        "stash_objects_read_only": True,
        "third_parent_tree_entry_count": len(entries),
        "third_parent_tree_entries": entries,
    }


def _normalize_timestamps(text: str) -> str:
    return TIMESTAMP_RE.sub(METADATA_PLACEHOLDER, text)


def _normalize_text_metadata(text: str) -> str:
    return HEX64_RE.sub(METADATA_PLACEHOLDER, _normalize_timestamps(text))


def normalize_python_ast_dump(source: str) -> str:
    """Normalize only dead simple assignments and redundant f-string prefixes."""
    tree = ast.parse(source)
    loaded_names = {
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }

    def _strip_dead(statements: list[ast.stmt]) -> list[ast.stmt]:
        kept: list[ast.stmt] = []
        for statement in statements:
            if (
                isinstance(statement, ast.Assign)
                and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name)
                and statement.targets[0].id not in loaded_names
            ):
                continue
            kept.append(statement)
        return kept

    class Normalizer(ast.NodeTransformer):
        def visit_Module(self, node: ast.Module) -> ast.AST:
            self.generic_visit(node)
            node.body = _strip_dead(node.body)
            return node

        def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
            self.generic_visit(node)
            node.body = _strip_dead(node.body)
            return node

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AST:
            self.generic_visit(node)
            node.body = _strip_dead(node.body)
            return node

        def visit_JoinedStr(self, node: ast.JoinedStr) -> ast.AST:
            self.generic_visit(node)
            if (
                len(node.values) == 1
                and isinstance(node.values[0], ast.Constant)
                and isinstance(node.values[0].value, str)
            ):
                return ast.copy_location(ast.Constant(value=node.values[0].value), node)
            return node

    Normalizer().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.dump(tree, include_attributes=False)


def extract_python_numeric_tokens(source: str) -> list[str]:
    tokens: list[str] = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.NUMBER:
            tokens.append(token.string)
    return tokens


def compute_line_changes(old_text: str, new_text: str) -> list[dict[str, Any]]:
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    events: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace":
            old_count = i2 - i1
            new_count = j2 - j1
            if old_count == new_count:
                for offset in range(old_count):
                    events.append(
                        {
                            "op": "replace",
                            "old_line_no": i1 + offset + 1,
                            "new_line_no": j1 + offset + 1,
                            "old_line": old_lines[i1 + offset],
                            "new_line": new_lines[j1 + offset],
                        }
                    )
            else:
                events.append(
                    {
                        "op": "replace_block",
                        "old_line_no": i1 + 1,
                        "new_line_no": j1 + 1,
                        "old_line": "\n".join(old_lines[i1:i2]),
                        "new_line": "\n".join(new_lines[j1:j2]),
                    }
                )
        elif tag == "delete":
            for offset in range(i1, i2):
                events.append(
                    {
                        "op": "delete",
                        "old_line_no": offset + 1,
                        "new_line_no": None,
                        "old_line": old_lines[offset],
                        "new_line": "",
                    }
                )
        elif tag == "insert":
            for offset in range(j1, j2):
                events.append(
                    {
                        "op": "insert",
                        "old_line_no": None,
                        "new_line_no": offset + 1,
                        "old_line": "",
                        "new_line": new_lines[offset],
                    }
                )
    return events


def extract_json_leaf_diffs(
    old_obj: Any,
    new_obj: Any,
    path: str = "$",
) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    if type(old_obj) is not type(new_obj):
        diffs.append(
            {
                "locator": path,
                "change_type": "type_changed",
                "old_value": repr(old_obj),
                "new_value": repr(new_obj),
                "classification": "UNCLASSIFIED",
            }
        )
        return diffs
    if isinstance(old_obj, dict):
        for key in sorted(set(old_obj) | set(new_obj)):
            child_path = f"{path}.{key}"
            if key not in old_obj:
                diffs.append(
                    {
                        "locator": child_path,
                        "change_type": "key_added",
                        "old_value": "",
                        "new_value": repr(new_obj[key]),
                        "classification": "UNCLASSIFIED",
                    }
                )
            elif key not in new_obj:
                diffs.append(
                    {
                        "locator": child_path,
                        "change_type": "key_removed",
                        "old_value": repr(old_obj[key]),
                        "new_value": "",
                        "classification": "UNCLASSIFIED",
                    }
                )
            else:
                diffs.extend(extract_json_leaf_diffs(old_obj[key], new_obj[key], child_path))
        return diffs
    if isinstance(old_obj, list):
        if len(old_obj) != len(new_obj):
            diffs.append(
                {
                    "locator": path,
                    "change_type": "list_length_changed",
                    "old_value": str(len(old_obj)),
                    "new_value": str(len(new_obj)),
                    "classification": "UNCLASSIFIED",
                }
            )
            return diffs
        for index, (old_item, new_item) in enumerate(zip(old_obj, new_obj)):
            diffs.extend(
                extract_json_leaf_diffs(old_item, new_item, f"{path}[{index}]")
            )
        return diffs
    if old_obj != new_obj:
        key = path.rsplit(".", 1)[-1]
        old_text = str(old_obj)
        new_text = str(new_obj)
        if (
            key == "generated_at_utc"
            and TIMESTAMP_RE.search(old_text)
            and TIMESTAMP_RE.search(new_text)
        ):
            classification = "TIMESTAMP_METADATA"
        elif (
            (key == "sha256" or key.endswith("_sha256"))
            and HEX64_RE.fullmatch(old_text)
            and HEX64_RE.fullmatch(new_text)
        ):
            classification = "DERIVED_SHA256_METADATA"
        else:
            classification = "UNCLASSIFIED"
        diffs.append(
            {
                "locator": path,
                "change_type": "value_changed",
                "old_value": old_text,
                "new_value": new_text,
                "classification": classification,
            }
        )
    return diffs


def extract_json_numeric_leaves(
    value: Any,
    path: str = "$",
) -> list[tuple[str, str, str]]:
    leaves: list[tuple[str, str, str]] = []
    if isinstance(value, dict):
        for key in sorted(value):
            leaves.extend(extract_json_numeric_leaves(value[key], f"{path}.{key}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            leaves.extend(extract_json_numeric_leaves(item, f"{path}[{index}]"))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        leaves.append((path, type(value).__name__, repr(value)))
    return leaves


def _is_dead_simple_assignment(line: str, source: str) -> bool:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return False
    try:
        tree = ast.parse(textwrap.dedent(stripped))
    except SyntaxError:
        return False
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.Assign):
        return False
    node = tree.body[0]
    if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
        return False
    name = node.targets[0].id
    loaded = any(
        isinstance(child, ast.Name)
        and isinstance(child.ctx, ast.Load)
        and child.id == name
        for child in ast.walk(ast.parse(source))
    )
    return not loaded


def _classify_python_events(
    old_text: str,
    new_text: str,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    errors: list[str] = []
    events = compute_line_changes(old_text, new_text)
    records: list[dict[str, Any]] = []
    old_ast = normalize_python_ast_dump(old_text)
    new_ast = normalize_python_ast_dump(new_text)
    normalized_ast_equal = old_ast == new_ast
    if not normalized_ast_equal:
        errors.append("normalized Python AST differs beyond dead-store/f-string normalization")
    old_comments = [
        token.string
        for token in tokenize.generate_tokens(io.StringIO(old_text).readline)
        if token.type == tokenize.COMMENT
    ]
    new_comments = [
        token.string
        for token in tokenize.generate_tokens(io.StringIO(new_text).readline)
        if token.type == tokenize.COMMENT
    ]
    comments_equal = old_comments == new_comments
    if not comments_equal:
        errors.append("Python comments differ")
    old_numbers = extract_python_numeric_tokens(old_text)
    new_numbers = extract_python_numeric_tokens(new_text)
    if old_numbers != new_numbers:
        errors.append("Python numeric literal tokens differ")
    for event in events:
        classification = "UNCLASSIFIED"
        detail = ""
        if event["op"] == "delete":
            if _is_dead_simple_assignment(event["old_line"], old_text):
                classification = "DEAD_STORE_ASSIGNMENT_REMOVAL"
                detail = "simple local assignment whose target is never loaded was removed"
        elif event["op"] == "replace":
            old_stripped = event["old_line"].strip()
            new_stripped = event["new_line"].strip()
            if (
                len(old_stripped) > 2
                and old_stripped[0] == "f"
                and old_stripped[1] in ("'", '"')
                and old_stripped[1:] == new_stripped
                and "{" not in old_stripped[2:]
            ):
                classification = "REDUNDANT_FSTRING_PREFIX_REMOVAL"
                detail = "f-string literal without interpolation had redundant f prefix removed"
        if classification == "UNCLASSIFIED":
            errors.append(f"unclassified Python change at line {event['old_line_no']}")
        records.append({**event, "classification": classification, "detail": detail})
    checks = {
        "normalized_ast_equal": normalized_ast_equal,
        "comments_equal": comments_equal,
        "numeric_literals_equal": old_numbers == new_numbers,
        "numeric_literal_count": len(old_numbers),
        "numeric_mutations": 0 if old_numbers == new_numbers else 1,
    }
    return records, checks, errors


def _classify_markdown_events(
    old_text: str,
    new_text: str,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    errors: list[str] = []
    events = compute_line_changes(old_text, new_text)
    records: list[dict[str, Any]] = []
    for event in events:
        classification = "UNCLASSIFIED"
        detail = ""
        if event["op"] == "replace":
            old_line = event["old_line"]
            new_line = event["new_line"]
            if _normalize_timestamps(old_line) == _normalize_timestamps(new_line):
                classification = "TIMESTAMP_METADATA"
                detail = "only ISO UTC generation timestamp differs"
            elif _normalize_text_metadata(old_line) == _normalize_text_metadata(new_line):
                classification = "DERIVED_SHA256_METADATA"
                detail = "only 64-hex SHA-256 metadata differs"
        if classification == "UNCLASSIFIED":
            errors.append(f"unclassified markdown change at line {event['old_line_no']}")
        records.append({**event, "classification": classification, "detail": detail})
    normalized_equal = _normalize_text_metadata(old_text) == _normalize_text_metadata(new_text)
    if not normalized_equal:
        errors.append("markdown differs beyond timestamp/64-hex metadata normalization")
    checks = {
        "metadata_normalized_text_equal": normalized_equal,
        "numeric_mutations": 0 if normalized_equal else 1,
    }
    return records, checks, errors


def evaluate_file_semantics(
    relpath: str,
    original_bytes: bytes,
    recovery_bytes: bytes,
    current_bytes: bytes,
) -> dict[str, Any]:
    """Return classified changes and numeric-invariance checks for one file."""
    errors: list[str] = []
    changes: list[dict[str, Any]] = []
    numeric_mutations = 0
    if current_bytes != recovery_bytes:
        errors.append("current file bytes differ from recovery commit bytes")
    if original_bytes == recovery_bytes:
        if current_bytes != original_bytes:
            errors.append("unchanged file current bytes differ from original")
        return {
            "repo_relative_path": relpath,
            "original_equals_recovery": True,
            "current_equals_recovery": current_bytes == recovery_bytes,
            "changes": [],
            "errors": errors,
            "checks": {
                "byte_identical_original_recovery": True,
                "numeric_mutations": 0,
            },
            "numeric_mutations": 0,
            "unified_diff": "",
        }
    try:
        old_text = original_bytes.decode("utf-8")
        new_text = recovery_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return {
            "repo_relative_path": relpath,
            "original_equals_recovery": False,
            "current_equals_recovery": current_bytes == recovery_bytes,
            "changes": [],
            "errors": [f"cannot decode changed file as UTF-8: {exc}"],
            "checks": {},
            "numeric_mutations": 0,
            "unified_diff": "",
        }
    unified = "".join(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"stash_third_parent:{relpath}",
            tofile=f"recovery_commit:{relpath}",
            n=2,
        )
    )
    if relpath.endswith(".json"):
        old_obj = json.loads(old_text)
        new_obj = json.loads(new_text)
        raw_changes = extract_json_leaf_diffs(old_obj, new_obj)
        for change in raw_changes:
            if change["classification"] == "UNCLASSIFIED":
                errors.append(f"unclassified JSON leaf change at {change['locator']}")
            changes.append(
                {
                    "op": change["change_type"],
                    "locator": change["locator"],
                    "old_value": change["old_value"],
                    "new_value": change["new_value"],
                    "old_line": "",
                    "new_line": "",
                    "classification": change["classification"],
                    "detail": "JSON metadata leaf changed",
                }
            )
        old_numeric = extract_json_numeric_leaves(old_obj)
        new_numeric = extract_json_numeric_leaves(new_obj)
        numeric_equal = old_numeric == new_numeric
        if not numeric_equal:
            numeric_mutations = sum(
                1
                for old_item, new_item in zip(old_numeric, new_numeric)
                if old_item != new_item
            ) + abs(len(old_numeric) - len(new_numeric))
            errors.append("JSON numeric leaf values differ")
        checks = {
            "json_numeric_leaves_equal": numeric_equal,
            "json_numeric_leaf_count": len(old_numeric),
            "json_changed_leaf_count": len(raw_changes),
            "numeric_mutations": numeric_mutations,
        }
    elif relpath.endswith(".md"):
        changes, checks, md_errors = _classify_markdown_events(old_text, new_text)
        errors.extend(md_errors)
        numeric_mutations = int(checks["numeric_mutations"])
    elif relpath.endswith(".py"):
        changes, checks, py_errors = _classify_python_events(old_text, new_text)
        errors.extend(py_errors)
        numeric_mutations = int(checks["numeric_mutations"])
    else:
        errors.append(f"unsupported changed file type for {relpath}")
        checks = {"numeric_mutations": 0}
    return {
        "repo_relative_path": relpath,
        "original_equals_recovery": False,
        "current_equals_recovery": current_bytes == recovery_bytes,
        "changes": changes,
        "errors": errors,
        "checks": checks,
        "numeric_mutations": numeric_mutations,
        "unified_diff": unified,
    }


def reconstruct_and_audit() -> dict[str, Any]:
    stash_info = verify_stash_provenance()
    isolated_root = EVIDENCE_DIR / ISOLATED_DIR_NAME
    isolated_root.mkdir(parents=True, exist_ok=True)
    tree_entries = {entry["path"]: entry for entry in stash_info["third_parent_tree_entries"]}
    records: list[dict[str, Any]] = []
    all_changes: list[dict[str, Any]] = []
    per_file_semantics: list[dict[str, Any]] = []
    isolated_files: list[dict[str, Any]] = []
    errors: list[str] = []
    current_head = run_git_read_only("rev-parse", "HEAD").decode("ascii").strip()
    for relpath in EXPECTED_RELPATHS:
        original_bytes = read_git_blob(STASH_THIRD_PARENT, relpath)
        recovery_bytes = read_git_blob(RECOVERY_COMMIT, relpath)
        current_path = REPO_ROOT / relpath
        if not current_path.is_file():
            raise RuntimeError(f"current working-tree file missing: {relpath}")
        current_bytes = current_path.read_bytes()
        head_bytes = read_git_blob("HEAD", relpath)
        original_oid = git_blob_oid(original_bytes)
        recovery_oid = git_blob_oid(recovery_bytes)
        current_oid = git_blob_oid(current_bytes)
        if original_oid != EXPECTED_ORIGINAL_BLOBS[relpath]:
            errors.append(f"original blob mismatch: {relpath}")
        if recovery_oid != EXPECTED_RECOVERY_BLOBS[relpath]:
            errors.append(f"recovery blob mismatch: {relpath}")
        if tree_entries[relpath]["oid"] != original_oid:
            errors.append(f"ls-tree OID mismatch: {relpath}")
        if current_bytes != head_bytes:
            errors.append(f"working-tree file differs from HEAD: {relpath}")
        isolated_path = isolated_root / relpath
        isolated_path.parent.mkdir(parents=True, exist_ok=True)
        isolated_path.write_bytes(original_bytes)
        isolated_bytes = isolated_path.read_bytes()
        isolated_ok = (
            isolated_bytes == original_bytes
            and sha256_bytes(isolated_bytes) == sha256_bytes(original_bytes)
            and git_blob_oid(isolated_bytes) == original_oid
        )
        if not isolated_ok:
            errors.append(f"isolated reconstruction mismatch: {relpath}")
        isolated_relpath = str(isolated_path.relative_to(REPO_ROOT))
        isolated_files.append(
            {
                "repo_relative_path": relpath,
                "isolated_relative_path": isolated_relpath,
                "bytes": len(isolated_bytes),
                "sha256": sha256_bytes(isolated_bytes),
                "git_blob_oid": git_blob_oid(isolated_bytes),
                "matches_original": isolated_ok,
            }
        )
        records.append(
            {
                "repo_relative_path": relpath,
                "original_stash_commit": STASH_COMMIT,
                "original_third_parent_commit": STASH_THIRD_PARENT,
                "original_third_parent_tree": STASH_THIRD_PARENT_TREE,
                "original_blob_oid": original_oid,
                "original_sha256": sha256_bytes(original_bytes),
                "original_bytes": len(original_bytes),
                "recovery_commit": RECOVERY_COMMIT,
                "recovery_blob_oid": recovery_oid,
                "recovery_sha256": sha256_bytes(recovery_bytes),
                "recovery_bytes": len(recovery_bytes),
                "current_head": current_head,
                "current_blob_oid": current_oid,
                "current_sha256": sha256_bytes(current_bytes),
                "current_bytes": len(current_bytes),
                "original_equals_recovery": original_bytes == recovery_bytes,
                "current_equals_recovery": current_bytes == recovery_bytes,
                "current_equals_head": current_bytes == head_bytes,
                "changed_between_original_and_recovery": original_bytes != recovery_bytes,
                "isolated_reconstruction_relative_path": isolated_relpath,
                "isolated_reconstruction_sha256": sha256_bytes(isolated_bytes),
                "isolated_matches_original": isolated_ok,
            }
        )
        semantics = evaluate_file_semantics(
            relpath, original_bytes, recovery_bytes, current_bytes
        )
        errors.extend(f"{relpath}: {item}" for item in semantics["errors"])
        per_file_semantics.append(semantics)
        for change in semantics["changes"]:
            all_changes.append(
                {
                    "repo_relative_path": relpath,
                    "change_scope": "file_content",
                    "locator": change.get("locator")
                    or (
                        f"line:{change.get('old_line_no')}->{change.get('new_line_no')}"
                        if change.get("new_line_no") is not None
                        else f"delete_line:{change.get('old_line_no')}"
                    ),
                    "change_type": change.get("op", ""),
                    "original_value": change.get("old_value", change.get("old_line", "")),
                    "recovery_value": change.get("new_value", change.get("new_line", "")),
                    "classification": change["classification"],
                    "invariant_safe": change["classification"] != "UNCLASSIFIED",
                    "detail": change.get("detail", ""),
                }
            )
    changed_paths = [row["repo_relative_path"] for row in records if row["changed_between_original_and_recovery"]]
    if tuple(changed_paths) != EXPECTED_CHANGED_PATHS:
        errors.append(f"changed path set differs from expected: {changed_paths!r}")
    if errors:
        raise RuntimeError("lineage audit failed closed: " + "; ".join(errors))
    for index, change in enumerate(all_changes, start=1):
        change["change_id"] = f"D{index:03d}"
    return {
        "schema_id": SCHEMA_ID,
        "kind": "stage2_5_7_w1_task4_stash_third_parent_lineage_audit",
        "stage": "2.5.7",
        "worker": "W1",
        "task_id": "4",
        "branch": BRANCH,
        "task_start_head": TASK_START_HEAD,
        "head_at_generation": current_head,
        "stash_audit": stash_info,
        "recovery_commit": RECOVERY_COMMIT,
        "isolated_reconstruction": {
            "directory": str(isolated_root.relative_to(REPO_ROOT)),
            "source_git_object": STASH_THIRD_PARENT,
            "source_tree_object": STASH_THIRD_PARENT_TREE,
            "method": "git show <stash_third_parent_commit>:<repo_relative_path>",
            "file_count": len(isolated_files),
            "all_files_reconstructed": all(item["matches_original"] for item in isolated_files),
            "all_sha256_match_original": all(item["matches_original"] for item in isolated_files),
            "all_git_blob_oids_match_original": all(item["matches_original"] for item in isolated_files),
            "files": isolated_files,
        },
        "initial_recovery_observation_state": "UNKNOWN",
        "initial_recovery_observation_statement": (
            "The observed state of the eight files at the moment of the initial Stage 2.5.5 "
            "recovery is UNKNOWN. This audit proves only the byte contents of the recorded "
            "stash third-parent git objects, recovery commit 1c67def73, and the current tree; "
            "it does not reconstruct who observed what at recovery time."
        ),
        "hash_table": {
            "csv_file": OUTPUT_HASH_TABLE_CSV,
            "columns": list(records[0].keys()),
            "records": records,
        },
        "semantic_diff": {
            "csv_file": OUTPUT_SEMANTIC_DIFF_CSV,
            "changed_file_count": len(changed_paths),
            "unchanged_file_count": len(records) - len(changed_paths),
            "change_count": len(all_changes),
            "all_changes_classified_safe": all(item["invariant_safe"] for item in all_changes),
            "unclassified_change_count": sum(
                1 for item in all_changes if not item["invariant_safe"]
            ),
            "changes": all_changes,
            "per_file": [
                {
                    "repo_relative_path": item["repo_relative_path"],
                    "original_equals_recovery": item["original_equals_recovery"],
                    "current_equals_recovery": item["current_equals_recovery"],
                    "change_count": len(item["changes"]),
                    "classifications": sorted(
                        {change["classification"] for change in item["changes"]}
                    ),
                    "checks": item["checks"],
                    "numeric_mutations": item["numeric_mutations"],
                    "errors": item["errors"],
                    "unified_diff": item["unified_diff"],
                }
                for item in per_file_semantics
            ],
        },
        "numeric_invariance": {
            "all_checks_passed": all(
                item["numeric_mutations"] == 0 and not item["errors"]
                for item in per_file_semantics
            ),
            "numeric_mutations_detected": sum(
                item["numeric_mutations"] for item in per_file_semantics
            ),
            "per_file": {
                item["repo_relative_path"]: {
                    **item["checks"],
                    "numeric_mutations": item["numeric_mutations"],
                    "errors": item["errors"],
                }
                for item in per_file_semantics
            },
        },
        "summary": {
            "file_count": len(records),
            "original_vs_recovery_unchanged_count": len(records) - len(changed_paths),
            "original_vs_recovery_changed_count": len(changed_paths),
            "changed_paths": changed_paths,
            "current_matches_recovery_count": sum(
                1 for row in records if row["current_equals_recovery"]
            ),
            "isolated_reconstruction_count": len(isolated_files),
            "semantic_change_count": len(all_changes),
            "all_changes_classified_safe": all(item["invariant_safe"] for item in all_changes),
            "numeric_mutations_detected": sum(
                item["numeric_mutations"] for item in per_file_semantics
            ),
            "initial_recovery_observation_state": "UNKNOWN",
            "stash_modified": False,
        },
        "frozen_invariants": {
            "official_K": 101,
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "R4_1_STATUS": "BLOCKED",
            "vault_sealed": False,
            "STAGE2_TRAINING_AUTHORIZED": False,
            "locked_v1_present": LOCKED_V1.exists(),
            "claim_flags": {
                "calibrated": False,
                "claim_safe": False,
                "product_qualified": False,
                "scientific_validity_green": False,
                "scientifically_validated": False,
            },
        },
        "non_sealing_zero_torch_scope": {
            "script_imports_torch": False,
            "script_uses_network": False,
            "docking_executed": False,
            "model_inference_executed": False,
            "training_executed": False,
            "gpu_used": False,
            "frozen_evidence_modified": False,
            "stash_modified": False,
        },
        "limitations": [
            "Initial recovery observation state is UNKNOWN; only git object bytes and current "
            "working-tree bytes are verified.",
            "Semantic classification is limited to the four files that differ between the "
            "stash third parent and recovery commit 1c67def73; unchanged files are verified "
            "byte-identically.",
            "The isolated reconstruction reproduces the stash third-parent snapshot, not the "
            "state of the working directory at stash creation.",
            "This audit performs no new acquisition, no docking, no model inference, no "
            "training, no network access, and no sealing.",
        ],
        "script_path": str(SCRIPT_PATH.relative_to(REPO_ROOT)),
        "script_sha256": sha256_bytes(SCRIPT_PATH.read_bytes()),
    }


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})


def _escape_md_code_cell(value: Any) -> str:
    text = str(value)
    for old, new in (
        ("&", "&amp;"),
        ("<", "&lt;"),
        (">", "&gt;"),
        ("`", "&#96;"),
        ("|", "&#124;"),
        ("\n", " "),
    ):
        text = text.replace(old, new)
    return text


def render_markdown(evidence: dict[str, Any]) -> str:
    summary = evidence["summary"]
    stash = evidence["stash_audit"]
    lines = [
        "# Stage 2.5.7 W1 — Task ④ Stash Third-Parent Lineage and Numeric-Invariance Audit",
        "",
        f"- Generated: `{evidence['generated_at_utc']}`",
        f"- Branch: `{evidence['branch']}`; task start HEAD: `{evidence['task_start_head']}`; HEAD at generation: `{evidence['head_at_generation']}`",
        "- `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `R4_1_STATUS = BLOCKED`, official `K=101`, official Ki `2/200`, Kd `0/200`",
        "- Non-sealing, zero-torch, zero-network (read-only local git object reads only); frozen evidence and stash untouched.",
        "",
        "## Executive summary",
        "",
        f"- Stash commit `{stash['stash_commit']}` has third parent tree `{stash['stash_third_parent_tree']}` containing exactly **{stash['third_parent_tree_entry_count']}** files.",
        f"- All **{summary['isolated_reconstruction_count']}** files were reconstructed into `{evidence['isolated_reconstruction']['directory']}` using `git show <tree>:<path>`; every SHA-256 and git blob OID matches the stash third-parent original.",
        f"- Original vs recovery commit `{evidence['recovery_commit']}`: **{summary['original_vs_recovery_unchanged_count']} unchanged**, **{summary['original_vs_recovery_changed_count']} changed**.",
        f"- Current working tree matches recovery for **{summary['current_matches_recovery_count']}/8** files.",
        f"- All **{summary['semantic_change_count']}** line/leaf differences are classified as timestamp metadata, derived SHA-256 metadata, dead-store removal, or redundant f-string-prefix removal; unclassified changes = 0.",
        f"- Numeric mutations detected: **{summary['numeric_mutations_detected']}**; all numeric-invariance checks passed: `{evidence['numeric_invariance']['all_checks_passed']}`.",
        f"- **`initial_recovery_observation_state = {evidence['initial_recovery_observation_state']}`** — the files observed at the instant of initial recovery cannot be certified.",
        "- Stash was not modified, and no new collection, docking, inference, training, GPU, or network work was performed.",
        "",
        "## Stash / commit provenance",
        "",
        f"- Stash commit: `{stash['stash_commit']}` ({stash['stash_commit_short']}); message: `{stash['stash_commit_message_subject']}`",
        f"- Parents: `{stash['stash_first_parent']}`, `{stash['stash_index_parent']}`, `{stash['stash_third_parent']}`; third-parent tree: `{stash['stash_third_parent_tree']}`",
        f"- `refs/stash`: `{stash['stash_ref_value']}` (matches stash commit: `{stash['stash_ref_matches_stash_commit']}`)",
        f"- Recovery commit: `{evidence['recovery_commit']}`",
        "",
        "## Original / recovery / current hash table",
        "",
        "| repo-relative path | original blob | recovery blob | original SHA-256 | recovery/current SHA-256 | changed |",
        "|---|---|---|---|---|---|",
    ]
    for row in evidence["hash_table"]["records"]:
        lines.append(
            "| `{path}` | `{ob}` | `{rb}` | `{osha}` | `{rsha}` | `{changed}` |".format(
                path=row["repo_relative_path"],
                ob=row["original_blob_oid"][:12],
                rb=row["recovery_blob_oid"][:12],
                osha=row["original_sha256"][:16],
                rsha=row["recovery_sha256"][:16],
                changed=row["changed_between_original_and_recovery"],
            )
        )
    lines.extend(
        [
            "",
            f"Full 40-hex blob OIDs, full SHA-256 digests, byte counts, isolated paths and current-file hashes are in `{OUTPUT_HASH_TABLE_CSV}` and the JSON evidence.",
            "",
            "## Semantic diff (stash third parent → recovery commit)",
            "",
            "| id | file | locator | classification | original | recovery |",
            "|---|---|---|---|---|---|",
        ]
    )
    for change in evidence["semantic_diff"]["changes"]:
        old_value = _escape_md_code_cell(change["original_value"])
        new_value = _escape_md_code_cell(change["recovery_value"])
        lines.append(
            f"| {change['change_id']} | `{Path(change['repo_relative_path']).name}` | `{change['locator']}` | `{change['classification']}` | <code>{old_value}</code> | <code>{new_value}</code> |"
        )
    lines.extend(
        [
            "",
            "## Numeric-invariance checks",
            "",
        ]
    )
    for file_summary in evidence["semantic_diff"]["per_file"]:
        if file_summary["original_equals_recovery"]:
            lines.append(
                f"- `{file_summary['repo_relative_path']}`: byte-identical; numeric mutations = 0."
            )
        else:
            checks = json.dumps(file_summary["checks"], sort_keys=True)
            lines.append(
                f"- `{file_summary['repo_relative_path']}`: classifications={file_summary['classifications']}, numeric mutations={file_summary['numeric_mutations']}, checks=`{checks}`."
            )
    lines.extend(
        [
            "",
            "## Limitations",
            "",
            "- `initial_recovery_observation_state = UNKNOWN`: only git object bytes and current working-tree bytes are certified; the observation state at initial recovery time is not recoverable from these artifacts.",
            "- The semantic classification covers every textual difference between the stash third parent and recovery commit for the eight files; four CSV files are byte-identical and four text files contain only the 11 classified changes.",
            "- This audit is read-only with respect to the stash and frozen evidence; no new data acquisition or scientific evaluation was performed.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    evidence = reconstruct_and_audit()
    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )
    evidence["generated_at_utc"] = generated_at
    hash_rows = evidence["hash_table"]["records"]
    write_csv(
        EVIDENCE_DIR / OUTPUT_HASH_TABLE_CSV,
        hash_rows,
        evidence["hash_table"]["columns"],
    )
    diff_rows = [
        {
            **change,
            "invariant_safe": "true" if change["invariant_safe"] else "false",
        }
        for change in evidence["semantic_diff"]["changes"]
    ]
    diff_fieldnames = [
        "change_id",
        "repo_relative_path",
        "change_scope",
        "locator",
        "change_type",
        "original_value",
        "recovery_value",
        "classification",
        "invariant_safe",
        "detail",
    ]
    write_csv(EVIDENCE_DIR / OUTPUT_SEMANTIC_DIFF_CSV, diff_rows, diff_fieldnames)
    md_text = render_markdown(evidence)
    md_path = EVIDENCE_DIR / OUTPUT_MD
    md_path.write_text(md_text, encoding="utf-8")
    output_files: dict[str, dict[str, Any]] = {}
    for filename in (OUTPUT_HASH_TABLE_CSV, OUTPUT_SEMANTIC_DIFF_CSV, OUTPUT_MD):
        path = EVIDENCE_DIR / filename
        data = path.read_bytes()
        output_files[filename] = {"bytes": len(data), "sha256": sha256_bytes(data)}
    for item in evidence["isolated_reconstruction"]["files"]:
        path = REPO_ROOT / item["isolated_relative_path"]
        data = path.read_bytes()
        output_files[str(path.relative_to(EVIDENCE_DIR))] = {
            "bytes": len(data),
            "sha256": sha256_bytes(data),
        }
    evidence["output_files_sha256"] = {
        "evidence_dir": str(EVIDENCE_DIR.relative_to(REPO_ROOT)),
        "files": output_files,
    }
    evidence["output_files_sha256"]["evidence_json_self_hash_note"] = (
        "JSON self-hash is not embedded; output_files_sha256 lists CSV, MD, and all eight "
        "isolated reconstruction files."
    )
    evidence["verification_commands"] = [
        "python3 benchmarks/docking_search_v2/step11_stage2_5_7_w1_stash_third_parent_lineage_audit.py",
        "python3 -m pytest -q tests/unit/test_step11_stage2_5_7_w1_stash_third_parent_lineage_audit.py",
        "python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_7_w1_stash_third_parent_lineage_audit.py tests/unit/test_step11_stage2_5_7_w1_stash_third_parent_lineage_audit.py",
    ]
    json_path = EVIDENCE_DIR / OUTPUT_JSON
    json_text = json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if len(json_text.encode("utf-8")) >= 2 * 1024 * 1024:
        raise RuntimeError("JSON evidence must stay under 2 MiB")
    json_path.write_text(json_text, encoding="utf-8")
    print(f"wrote {json_path.relative_to(REPO_ROOT)} ({json_path.stat().st_size} bytes)")
    print(f"wrote {md_path.relative_to(REPO_ROOT)} ({md_path.stat().st_size} bytes)")
    print(
        "files=8 changed=4 changes="
        f"{evidence['summary']['semantic_change_count']} numeric_mutations="
        f"{evidence['summary']['numeric_mutations_detected']} "
        "initial_recovery_observation_state=UNKNOWN"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
