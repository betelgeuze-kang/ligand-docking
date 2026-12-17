#!/usr/bin/env python3
"""Static Wave 5 scoring-readiness audit for the SF-1 real-scorer entry module.

Pure AST / hash inspection.  Never imports the product package, never loads a
molecule or receptor, never calls a scorer.  Re-runnable after Agent B lands or
updates ``betelgeuze_engine_v2/docking/external_real_scorer_entry.py``.

Exit status:
  0  every check PASS, or the entry module is not present yet
     (checks are reported as NOT_YET_PRESENT without failing prematurely)
  1  at least one check FAILed
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENTRY = (
    REPO_ROOT
    / "betelgeuze_engine_v2"
    / "docking"
    / "external_real_scorer_entry.py"
)

REQUIRED_APPROVAL_FIELDS = (
    "run_approval",
    "selection_sha256",
    "selection_candidate_ids",
    "code_sha256",
    "scorer_identity_sha256",
    "contract",
    "approval_digest_sha256",
)
REQUIRED_BINDING_TOKENS = (
    "candidate_set_sha256",
    "selection_sha256",
    "code_sha256",
    "scorer_identity_sha256",
    "APPROVAL_REUSED",
    "claim_approval",
)
REQUIRED_MONITOR_METHODS = ("start", "snapshot", "stop")
PUBLIC_SCORING_PREFIXES = ("run_", "execute_", "score_")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, object]] = []

    def add(self, check_id: str, status: str, detail: str) -> None:
        assert status in {"PASS", "FAIL", "NOT_YET_PRESENT"}
        self.checks.append(
            {"id": check_id, "status": status, "detail": detail}
        )

    def ok(self, check_id: str, condition: bool, detail: str) -> bool:
        self.add(check_id, "PASS" if condition else "FAIL", detail)
        return bool(condition)


def _top_level_functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _top_level_classes(tree: ast.Module) -> dict[str, ast.ClassDef]:
    return {
        node.name: node for node in tree.body if isinstance(node, ast.ClassDef)
    }


def _top_level_assignments(tree: ast.Module) -> dict[str, ast.AST]:
    values: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    values[target.id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.value is not None:
                values[node.target.id] = node.value
    return values


def _name_occurrences(node: ast.AST) -> dict[str, int]:
    counts: dict[str, int] = {}
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            counts[sub.id] = counts.get(sub.id, 0) + 1
        elif isinstance(sub, ast.Attribute):
            counts[sub.attr] = counts.get(sub.attr, 0) + 1
    return counts


def _call_lines(node: ast.AST, name: str) -> list[int]:
    lines = []
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call):
            continue
        func = sub.func
        called = (
            func.id
            if isinstance(func, ast.Name)
            else func.attr
            if isinstance(func, ast.Attribute)
            else None
        )
        if called == name:
            lines.append(sub.lineno)
    return sorted(lines)


def _class_field_names(node: ast.ClassDef) -> list[str]:
    names = []
    for item in node.body:
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            names.append(item.target.id)
    return names


def _is_none(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _eval_const(node: ast.AST | None) -> object | None:
    """Evaluate literal arithmetic constants (ast.literal_eval rejects * and **)."""
    if node is None:
        return None
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _eval_const(node.operand)
        if isinstance(value, (int, float)):
            return -value if isinstance(node.op, ast.USub) else value
        return None
    if isinstance(node, ast.BinOp) and isinstance(
        node.op, (ast.Add, ast.Sub, ast.Mult, ast.Pow, ast.FloorDiv, ast.Div)
    ):
        left = _eval_const(node.left)
        right = _eval_const(node.right)
        if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
            return None
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Pow):
            return left ** right
        if right == 0:
            return None
        return left // right if isinstance(node.op, ast.FloorDiv) else left / right
    return None


def audit_entry(entry: Path) -> dict[str, object]:
    audit = Audit()
    entry = entry.resolve()

    module_present = entry.is_file()
    audit.add(
        "entry_module_present",
        "PASS" if module_present else "NOT_YET_PRESENT",
        f"entry module {'found' if module_present else 'not found'}: {entry}",
    )
    if not module_present:
        for check_id in (
            "entry_module_parses",
            "approval_binding_fields_present",
            "call_cap_at_most_four",
            "resource_limits_declared",
            "fail_closed_default",
            "no_eager_native_import",
            "no_approval_bypass",
            "result_digest_verification_present",
            "scored_row_schema_present",
        ):
            audit.add(
                check_id,
                "NOT_YET_PRESENT",
                "depends on external_real_scorer_entry.py, which does not exist yet",
            )
        return _verdict(audit, entry, None, present=False)

    source = entry.read_text(encoding="utf-8")
    entry_sha = _sha256(entry)
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:  # pragma: no cover - defensive
        audit.add("entry_module_parses", "FAIL", f"SyntaxError: {exc}")
        return _verdict(audit, entry, entry_sha, present=True)
    audit.add(
        "entry_module_parses",
        "PASS",
        f"parsed {len(source.splitlines())} lines, sha256 {entry_sha}",
    )

    functions = _top_level_functions(tree)
    classes = _top_level_classes(tree)
    assignments = _top_level_assignments(tree)

    # --- approval binding fields -----------------------------------------
    approval_cls = classes.get("Sf1ExecutionApproval")
    if approval_cls is None:
        audit.add(
            "approval_binding_fields_present",
            "FAIL",
            "class Sf1ExecutionApproval not found",
        )
    else:
        fields = set(_class_field_names(approval_cls))
        missing = sorted(set(REQUIRED_APPROVAL_FIELDS) - fields)
        post_init = None
        for item in approval_cls.body:
            if isinstance(item, ast.FunctionDef) and item.name == "__post_init__":
                post_init = item
        digest_checked = post_init is not None and "approval_digest_sha256" in ast.unparse(
            post_init
        )
        audit.ok(
            "approval_binding_fields_present",
            not missing and digest_checked,
            (
                "fields=" + ",".join(sorted(fields))
                + (f"; missing={missing}" if missing else "")
                + f"; __post_init__ digest check={digest_checked}"
            ),
        )

    # --- call cap ----------------------------------------------------------
    max_calls = assignments.get("SF1_MAX_CALLS")
    cap_value = _eval_const(max_calls)
    approval_src = (
        ast.unparse(functions["verify_execution_approval"])
        if "verify_execution_approval" in functions
        else ""
    )
    uses_cap = "SF1_MAX_CALLS" in approval_src
    audit.ok(
        "call_cap_at_most_four",
        isinstance(cap_value, int) and 0 < cap_value <= 4 and uses_cap,
        f"SF1_MAX_CALLS={cap_value!r}; enforced in verify_execution_approval={uses_cap}",
    )

    # --- resource limits ---------------------------------------------------
    wall_value = _eval_const(assignments.get("SF1_MAX_WALL_SECONDS"))
    rss_value = _eval_const(assignments.get("SF1_MAX_RSS_BYTES"))
    snapshot_cls = classes.get("ResourceSnapshot")
    monitor_cls = classes.get("ResourceMonitor")
    snapshot_fields = set(_class_field_names(snapshot_cls)) if snapshot_cls else set()
    monitor_methods = set()
    if monitor_cls is not None:
        for item in monitor_cls.body:
            if isinstance(item, ast.FunctionDef):
                monitor_methods.add(item.name)
    declared_ok = (
        wall_value == 300
        and isinstance(rss_value, int)
        and rss_value == 4 * 1024 ** 3
        and {"wall_seconds", "rss_bytes"} <= snapshot_fields
        and set(REQUIRED_MONITOR_METHODS) <= monitor_methods
    )
    audit.ok(
        "resource_limits_declared",
        declared_ok,
        (
            f"wall={wall_value!r}s rss={rss_value!r}B "
            f"snapshot_fields={sorted(snapshot_fields)} "
            f"monitor_methods={sorted(monitor_methods - {'__class__'})}"
        ),
    )

    # --- fail-closed default ----------------------------------------------
    run_fn = functions.get("run_approved_sf1_scoring")
    default_fn = functions.get("_default_scorer_factory")
    run_src = ast.unparse(run_fn) if run_fn is not None else ""
    default_src = ast.unparse(default_fn) if default_fn is not None else ""
    run_counts = _name_occurrences(run_fn) if run_fn is not None else {}
    default_raises_block = bool(default_fn is not None) and (
        "RealScorerCallBlockedError" in default_src
        and "importlib.import_module" in default_src
    )
    run_defaults_to_blocked = "_default_scorer_factory" in run_src
    default_none = False
    if run_fn is not None:
        for arg, default in zip(
            run_fn.args.kwonlyargs, run_fn.args.kw_defaults
        ):
            if arg.arg == "scorer_factory":
                default_none = _is_none(default)
    audit.ok(
        "fail_closed_default",
        default_raises_block and run_defaults_to_blocked and default_none,
        (
            f"default_factory_blocks={default_raises_block} "
            f"run_falls_back_to_default={run_defaults_to_blocked} "
            f"scorer_factory_default_none={default_none}"
        ),
    )
    del run_counts

    # --- no eager native import -------------------------------------------
    module_level_native_import = False
    for node in tree.body:
        if isinstance(node, ast.Import):
            if any("native" in alias.name for alias in node.names):
                module_level_native_import = True
        elif isinstance(node, ast.ImportFrom):
            if node.module and "native" in node.module:
                module_level_native_import = True
    native_string_lines = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and "betelgeuze_engine_v2_native" in node.value
    ]
    default_lines = (
        {
            sub.lineno
            for sub in ast.walk(default_fn)
            if hasattr(sub, "lineno")
        }
        if default_fn
        else set()
    )
    native_confined = bool(native_string_lines) and all(
        line in default_lines for line in native_string_lines
    )
    audit.ok(
        "no_eager_native_import",
        not module_level_native_import and native_confined,
        (
            f"module_level_native_import={module_level_native_import}; "
            f"native references confined to _default_scorer_factory="
            f"{native_confined} (lines={native_string_lines})"
        ),
    )

    # --- no approval bypass path ------------------------------------------
    public_scoring_entries = sorted(
        name
        for name in functions
        if name.startswith(PUBLIC_SCORING_PREFIXES)
    )
    verify_fn = functions.get("verify_execution_approval")
    verify_calls = _call_lines(
        run_fn or ast.Module(body=[], type_ignores=[]), "verify_execution_approval"
    )
    verify_line = verify_calls[0] if verify_calls else None
    factory_mentions = [
        sub.lineno
        for sub in ast.walk(run_fn)
        if isinstance(sub, ast.Name) and sub.id == "_default_scorer_factory"
    ] if run_fn else []
    ledger_lines = _call_lines(
        run_fn or ast.Module(body=[], type_ignores=[]), "_ledger_approval_error"
    )
    factory_line = min(factory_mentions) if factory_mentions else None
    ledger_line = ledger_lines[0] if ledger_lines else None
    ordered = (
        verify_line is not None
        and (factory_line is None or verify_line < factory_line)
        and (ledger_line is None or verify_line < ledger_line)
    )
    ledger_error_fn = functions.get("_ledger_approval_error")
    binding_text = (
        (ast.unparse(verify_fn) if verify_fn is not None else "")
        + "\n"
        + run_src
        + "\n"
        + (ast.unparse(ledger_error_fn) if ledger_error_fn is not None else "")
    )
    binding_tokens_ok = bool(verify_fn is not None) and all(
        token in binding_text for token in REQUIRED_BINDING_TOKENS
    )
    audit.ok(
        "no_approval_bypass",
        (
            len(public_scoring_entries) == 1
            and public_scoring_entries == ["run_approved_sf1_scoring"]
            and verify_line is not None
            and ordered
            and binding_tokens_ok
        ),
        (
            f"public_scoring_entries={public_scoring_entries}; "
            f"verify_line={verify_line} factory_line={factory_line} "
            f"ledger_line={ledger_line}; binding_tokens={binding_tokens_ok}"
        ),
    )

    # --- result verification present --------------------------------------
    verifier = functions.get("verify_sf1_result_payload")
    result_cls = classes.get("Sf1ScoringRunResult")
    result_fields = set(_class_field_names(result_cls)) if result_cls else set()
    result_ok = (
        verifier is not None
        and {"result_sha256", "rows", "summary", "approval_digest_sha256"}
        <= result_fields
        and "real_scorer_called" in ast.unparse(verifier)
    )
    audit.ok(
        "result_digest_verification_present",
        result_ok,
        (
            f"verify_sf1_result_payload={verifier is not None}; "
            f"result_fields={sorted(result_fields)}; "
            f"summary real_scorer_called gate={'real_scorer_called' in (ast.unparse(verifier) if verifier else '')}"
        ),
    )

    # --- scored row schema -------------------------------------------------
    row_cls = classes.get("Sf1ScoredRow")
    row_fields = set(_class_field_names(row_cls)) if row_cls else set()
    row_post = None
    if row_cls is not None:
        for item in row_cls.body:
            if isinstance(item, ast.FunctionDef) and item.name == "__post_init__":
                row_post = ast.unparse(item)
    row_post_ok = bool(row_post) and all(
        token in row_post
        for token in ("score_status", "row_status", "score_binary64_hex", "error_code")
    )
    audit.ok(
        "scored_row_schema_present",
        {"score_status", "row_status", "score", "real_scorer_called", "call_attempted"}
        <= row_fields
        and row_post_ok,
        (
            f"fields={sorted(row_fields)}; "
            f"__post_init__ schema checks={row_post_ok}"
        ),
    )

    return _verdict(audit, entry, entry_sha, present=True)


def _verdict(
    audit: Audit, entry: Path, entry_sha: str | None, *, present: bool
) -> dict[str, object]:
    failed = [c["id"] for c in audit.checks if c["status"] == "FAIL"]
    not_yet = [c["id"] for c in audit.checks if c["status"] == "NOT_YET_PRESENT"]
    if failed:
        verdict = "FAIL"
    elif not_yet and not present:
        verdict = "NOT_READY"
    elif not_yet:
        verdict = "PASS_WITH_PENDING"
    else:
        verdict = "PASS"
    return {
        "tool": "tools/r7/audit_wave5_scoring_readiness.py",
        "schema_version": "betelgeuze.r7_wave5_scoring_readiness_audit/1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "entry_path": str(entry),
        "entry_present": present,
        "entry_sha256": entry_sha,
        "verdict": verdict,
        "exit_code": 1 if failed else 0,
        "summary": {
            "total": len(audit.checks),
            "passed": sum(
                1 for c in audit.checks if c["status"] == "PASS"
            ),
            "failed": len(failed),
            "not_yet_present": len(not_yet),
        },
        "failed_checks": failed,
        "checks": audit.checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--entry",
        type=Path,
        default=DEFAULT_ENTRY,
        help="path to external_real_scorer_entry.py",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="optional path to write the JSON verdict",
    )
    args = parser.parse_args(argv)

    report = audit_entry(args.entry)
    text = json.dumps(report, indent=2, ensure_ascii=False, sort_keys=False)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return int(report["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
