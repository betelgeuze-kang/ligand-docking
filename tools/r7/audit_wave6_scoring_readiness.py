"""R7 Wave 6 static scoring-readiness audit (Agent C, independent QA).

This audit is static and read-only.  It parses source text and Python ASTs only:
it never imports the audited product modules, never starts a subprocess, never
loads a molecule or receptor, never calls the native scorer, and never executes
a scorer worker.  Every finding is derived from file hashes, AST structure, and
literal constants.

The audit covers the Wave 6 P0-4 contract:

* the standalone supervisor module (stdlib-only, RLIMIT_AS, process-group kill,
  six result statuses, refusal when limits are unavailable, no retry);
* Agent B's entry point (hard 60 s per-call cap inside the 300 s total budget,
  call accounting fields, mock/real anti-mixing, approval-first ordering,
  supervisor-required real path, provenance fields, no native import);
* Agent B's adapter (production and test-double factories, expected pins,
  supervisor invocation with wall/memory budgets, no native import);
* the persistent ledger (existing-result overwrite refusal, failure classes);
* the corrected 60 s documentation wording.

Exit code 0 only when every check passes; otherwise 1.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

AUDIT_CONTRACT = "r7-wave6-scoring-readiness-audit/1.0.0"
AUDIT_SCOPE = "R7 Wave 6 P0-4"
EVALUATOR = 104
LIMITATIONS = (
    "static audit only: no module import, no subprocess, no real scorer/native "
    "call, no CASF loading, no molecule operation, no minimization/docking; "
    "behavioral enforcement is covered by "
    "tests/unit/test_r7_independent_wave6_*.py"
)

SUPERVISOR_MODULE = "betelgeuze_engine_v2/docking/scorer_resource_supervisor.py"
ENTRY_MODULE = "betelgeuze_engine_v2/docking/external_real_scorer_entry.py"
ADAPTER_MODULE = "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py"
RUNNER_MODULE = "betelgeuze_engine_v2/docking/external_scoring_runner.py"
REQUEST_DOC = "docs/r7/R7-SF-1-SCORING-EXECUTION-REQUEST.md"
QA_DOC = "docs/r7/R7-INDEPENDENT-QA-WAVE6.md"

SUPERVISOR_STATUSES = (
    "ok",
    "timeout",
    "memory_exceeded",
    "crashed",
    "protocol_error",
    "limits_unavailable",
)
ACCOUNTING_KEYS = (
    "calls_reserved",
    "calls_started",
    "calls_completed",
    "calls_failed",
    "calls_not_run",
    "calls_budget_consumed",
    "real_scorer_calls",
    "native_evaluator_calls_before",
    "native_evaluator_calls_after",
    "calls_pre_call_blocked",
    "calls_contract_violations",
)
PROVENANCE_FIELDS = (
    "scoring_terms",
    "config_fingerprint_sha256",
    "config_fingerprint_source",
    "backend_receipt_sha256",
    "backend_receipt",
    "scorer_kind",
    "native_called",
    "return_value_digest",
    "scorer_context_fingerprint_sha256",
    "authority_input_receipt_sha256",
    "native_effective_config_readback",
)
EXPECTED_PINS = ("c914ca62", "2b8cfac4", "2aec6085")
FORBIDDEN_IMPORT_ROOTS = {
    "torch",
    "rdkit",
    "numpy",
    "betelgeuze_engine_v2",
    "betelgeuze_engine_v2_native",
}
NATIVE_MODULE = "betelgeuze_engine_v2_native"


class AuditError(RuntimeError):
    """Raised when the audit cannot even read its inputs."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load(root: Path, relative: str) -> tuple[Path, str, ast.Module] | None:
    path = root / relative
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        raise AuditError(f"cannot parse {relative}: {exc}") from exc
    return path, text, tree


def _eval_const(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _eval_const(node.operand)
        if isinstance(value, (int, float)):
            return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp):
        left = _eval_const(node.left)
        right = _eval_const(node.right)
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Pow):
                return left**right
            if isinstance(node.op, ast.Div):
                return left / right
    return None


def _top_level_assignments(tree: ast.Module) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for statement in tree.body:
        targets: list[ast.AST] = []
        value: ast.AST | None = None
        if isinstance(statement, ast.Assign):
            targets = list(statement.targets)
            value = statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            targets = [statement.target]
            value = statement.value
        if value is None:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                values[target.id] = _eval_const(value)
    return values


def _functions(tree: ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _classes(tree: ast.Module) -> dict[str, ast.ClassDef]:
    return {
        node.name: node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
    }


def _string_constants(tree: ast.Module) -> set[str]:
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def _identifier_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.keyword) and node.arg:
            names.add(node.arg)
    return names


def _imports(tree: ast.Module, *, top_level_only: bool) -> list[tuple[str, int]]:
    nodes: Iterable[ast.AST]
    if top_level_only:
        nodes = tree.body
    else:
        nodes = ast.walk(tree)
    found: list[tuple[str, int]] = []
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            found.append((node.module or "", node.lineno))
    return found


def _all_calls(tree: ast.Module) -> list[ast.Call]:
    return [node for node in ast.walk(tree) if isinstance(node, ast.Call)]


def _call_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _keyword_names(call: ast.Call) -> set[str]:
    return {keyword.arg for keyword in call.keywords if keyword.arg}


def _call_lines(tree: ast.Module, name: str) -> list[int]:
    return sorted(call.lineno for call in _all_calls(tree) if _call_name(call) == name)


def _reference_lines(tree: ast.Module, name: str) -> list[int]:
    """Lines where ``name`` is used as a Name or Attribute (call or not)."""

    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == name:
            lines.append(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr == name:
            lines.append(node.lineno)
    return sorted(set(lines))


def _calls_with_keywords(
    tree: ast.Module, *, keywords: set[str], name_contains: str | None = None
) -> list[ast.Call]:
    matches: list[ast.Call] = []
    for call in _all_calls(tree):
        if not keywords.issubset(_keyword_names(call)):
            continue
        call_name = _call_name(call)
        if name_contains is not None and name_contains not in call_name:
            continue
        matches.append(call)
    return matches


def _function_params(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    arguments = function.args
    params = {arg.arg for arg in arguments.posonlyargs}
    params.update(arg.arg for arg in arguments.args)
    params.update(arg.arg for arg in arguments.kwonlyargs)
    if arguments.vararg is not None:
        params.add(arguments.vararg.arg)
    if arguments.kwarg is not None:
        params.add(arguments.kwarg.arg)
    return params


def _native_import_lines(tree: ast.Module) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name.split(".")[0] == NATIVE_MODULE for alias in node.names):
                lines.append(node.lineno)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.split(".")[0] == NATIVE_MODULE:
                lines.append(node.lineno)
        elif isinstance(node, ast.Call):
            if _call_name(node) != "import_module":
                continue
            if node.args and isinstance(node.args[0], ast.Constant):
                if isinstance(node.args[0].value, str):
                    if node.args[0].value.split(".")[0] == NATIVE_MODULE:
                        lines.append(node.lineno)
    return sorted(lines)


def _function_source(
    text: str, function: ast.FunctionDef | ast.AsyncFunctionDef
) -> str:
    lines = text.splitlines()
    start = max(function.lineno - 1, 0)
    end = function.end_lineno or function.lineno
    return "\n".join(lines[start:end])


class Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, check_id: str, passed: bool, detail: str) -> None:
        self.items.append(
            {"id": check_id, "status": "PASS" if passed else "FAIL", "detail": detail}
        )

    def failed(self) -> list[dict[str, Any]]:
        return [item for item in self.items if item["status"] != "PASS"]


def _missing(checks: Checks, prefix: str, relative: str) -> None:
    checks.add(f"{prefix}-MISSING", False, f"file not found: {relative}")


def audit(root: Path) -> dict[str, Any]:
    root = root.resolve()
    checks = Checks()
    hashes: dict[str, Any] = {}

    supervisor = _load(root, SUPERVISOR_MODULE)
    entry = _load(root, ENTRY_MODULE)
    adapter = _load(root, ADAPTER_MODULE)
    runner = _load(root, RUNNER_MODULE)
    request_doc = root / REQUEST_DOC
    qa_doc = root / QA_DOC

    for relative, loaded in (
        (SUPERVISOR_MODULE, supervisor),
        (ENTRY_MODULE, entry),
        (ADAPTER_MODULE, adapter),
        (RUNNER_MODULE, runner),
    ):
        path = root / relative
        if path.is_file():
            hashes[relative] = {"sha256": _sha256(path), "bytes": path.stat().st_size}
    for relative, path in ((REQUEST_DOC, request_doc), (QA_DOC, qa_doc)):
        if path.is_file():
            hashes[relative] = {"sha256": _sha256(path), "bytes": path.stat().st_size}

    # ------------------------------------------------------------------
    # Supervisor module checks
    # ------------------------------------------------------------------
    if supervisor is None:
        _missing(checks, "SUP", SUPERVISOR_MODULE)
    else:
        _, sup_text, sup_tree = supervisor
        sup_funcs = _functions(sup_tree)
        sup_strings = _string_constants(sup_tree)

        bad_imports: list[str] = []
        for module_name, line in _imports(sup_tree, top_level_only=True):
            root_name = module_name.split(".")[0]
            if (
                root_name in FORBIDDEN_IMPORT_ROOTS
                or root_name not in sys.stdlib_module_names
            ):
                bad_imports.append(f"{module_name}@{line}")
        checks.add(
            "SUP-01-stdlib-only-imports",
            not bad_imports,
            "module-level imports are stdlib-only and never torch/native/RDKit/project"
            if not bad_imports
            else f"forbidden/non-stdlib module-level imports: {bad_imports}",
        )

        run_function = sup_funcs.get("run_supervised_call")
        if run_function is None:
            checks.add("SUP-02-public-api", False, "run_supervised_call is missing")
        else:
            params = _function_params(run_function)
            required = {
                "worker_module",
                "worker_attr",
                "payload",
                "wall_seconds",
                "memory_bytes",
                "python_executable",
                "env",
            }
            checks.add(
                "SUP-02-public-api",
                required.issubset(params),
                "run_supervised_call exposes worker_module/worker_attr/payload/"
                "wall_seconds/memory_bytes/python_executable/env"
                if required.issubset(params)
                else f"missing parameters: {sorted(required - params)}",
            )

        missing_statuses = [
            status for status in SUPERVISOR_STATUSES if status not in sup_strings
        ]
        checks.add(
            "SUP-03-six-statuses",
            not missing_statuses,
            "all six statuses defined"
            if not missing_statuses
            else f"missing: {missing_statuses}",
        )

        rlimit_ok = "RLIMIT_AS" in sup_strings or "RLIMIT_AS" in sup_text
        rlimit_ok = rlimit_ok and "setrlimit" in sup_text
        checks.add(
            "SUP-04-RLIMIT_AS",
            rlimit_ok,
            "child applies RLIMIT_AS via setrlimit"
            if rlimit_ok
            else "RLIMIT_AS/setrlimit not found",
        )

        kill_ok = "start_new_session" in sup_text and "killpg" in sup_text
        shell_calls = [
            call
            for call in _all_calls(sup_tree)
            if _call_name(call) == "Popen"
            and any(
                keyword.arg == "shell"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is True
                for keyword in call.keywords
            )
        ]
        checks.add(
            "SUP-05-process-group-kill-no-shell",
            kill_ok and not shell_calls,
            "start_new_session + killpg present, no shell=True"
            if kill_ok and not shell_calls
            else f"kill_ok={kill_ok}, shell_true_calls={len(shell_calls)}",
        )

        platform_ok = (
            "platform_limits_available" in sup_funcs
            and "limits_unavailable" in sup_text
            and ("os.name" in sup_text or "sys.platform" in sup_text)
            and "limits_available" in sup_text
        )
        checks.add(
            "SUP-06-refuses-when-limits-unavailable",
            platform_ok,
            "platform capability check + injectable limits_available + limits_unavailable refusal"
            if platform_ok
            else "platform capability refusal is incomplete",
        )

        retry_ok = False
        if run_function is not None:
            source = _function_source(sup_text, run_function)
            retry_ok = source.count("Popen(") == 1 and not any(
                isinstance(node, (ast.While, ast.For))
                for node in ast.walk(run_function)
            )
        checks.add(
            "SUP-07-no-retry-path",
            retry_ok,
            "single Popen, no loop in run_supervised_call"
            if retry_ok
            else "retry/loop discovered",
        )

    # ------------------------------------------------------------------
    # Entry checks (Agent B)
    # ------------------------------------------------------------------
    entry_strings: set[str] = set()
    entry_names: set[str] = set()
    entry_text = ""
    entry_tree: ast.Module | None = None
    if entry is None:
        _missing(checks, "ENT", ENTRY_MODULE)
    else:
        _, entry_text, entry_tree = entry
        entry_assign = _top_level_assignments(entry_tree)
        entry_funcs = _functions(entry_tree)
        entry_strings = _string_constants(entry_tree)
        entry_names = _identifier_names(entry_tree)

        expected_constants = {
            "SF1_RESULT_CONTRACT": "r7-sf1-scoring-run-result/1.1.0",
            "SF1_SCORE_RESULT_CONTRACT": "r7-sf1-score-result/1.1.0",
            "SF1_MAX_CALL_WALL_SECONDS": 60.0,
            "SF1_CALL_ACCOUNTING_CONTRACT": "r7-sf1-call-accounting/1.0.0",
            "SF1_MAX_WALL_SECONDS": 300.0,
            "SF1_MAX_RSS_BYTES": 4 * 1024**3,
        }
        mismatches = [
            f"{name}={entry_assign.get(name)!r}!={wanted!r}"
            for name, wanted in expected_constants.items()
            if entry_assign.get(name) != wanted
        ]
        checks.add(
            "ENT-01-contracts-and-limits",
            not mismatches,
            "1.1.0 contracts, 60 s per-call cap, 300 s total, 4 GiB memory"
            if not mismatches
            else f"constant mismatch: {mismatches}",
        )

        scoring_function = entry_funcs.get("run_approved_sf1_scoring")
        if scoring_function is None:
            checks.add(
                "ENT-02-public-api", False, "run_approved_sf1_scoring is missing"
            )
        else:
            params = _function_params(scoring_function)
            required = {"supervisor", "scorer_loader", "native_evaluator_counter"}
            checks.add(
                "ENT-02-public-api",
                required.issubset(params),
                "run_approved_sf1_scoring exposes supervisor/scorer_loader/native_evaluator_counter"
                if required.issubset(params)
                else f"missing parameters: {sorted(required - params)}",
            )

        checks.add(
            "ENT-03-mock-real-mixing-rejected",
            "MOCK_REAL_MIXING" in entry_strings,
            "MOCK_REAL_MIXING refusal code present"
            if "MOCK_REAL_MIXING" in entry_strings
            else "MOCK_REAL_MIXING code not found",
        )

        missing_accounting = [
            key for key in ACCOUNTING_KEYS if key not in entry_strings
        ]
        checks.add(
            "ENT-04-call-accounting-fields",
            not missing_accounting,
            "all 11 call_accounting keys present"
            if not missing_accounting
            else f"missing call_accounting keys: {missing_accounting}",
        )

        entry_tokens = entry_strings | entry_names
        missing_provenance = [
            field for field in PROVENANCE_FIELDS if field not in entry_tokens
        ]
        checks.add(
            "ENT-05-provenance-fields",
            not missing_provenance,
            "provenance row fields present"
            if not missing_provenance
            else f"missing provenance fields: {missing_provenance}",
        )

        approval_ordering = False
        verification_lines = _call_lines(entry_tree, "verify_execution_approval")
        claim_lines = _reference_lines(entry_tree, "claim_approval")
        if verification_lines and claim_lines:
            approval_ordering = min(verification_lines) < min(claim_lines)
        checks.add(
            "ENT-06-approval-first",
            approval_ordering,
            "verify_execution_approval precedes claim_approval"
            if approval_ordering
            else "approval verification/claim ordering not found",
        )

        checks.add(
            "ENT-07-approval-missing-refusal",
            "APPROVAL_MISSING" in entry_strings
            and "ApprovalMissingError" in entry_names,
            "ApprovalMissingError/APPROVAL_MISSING present"
            if "APPROVAL_MISSING" in entry_strings
            else "missing-approval refusal not found",
        )

        supervisor_gate = (
            scoring_function is not None
            and "supervisor" in _function_source(entry_text, scoring_function)
            and "RealScorerCallBlockedError" in entry_names
            and "scorer_loader" in _identifier_names(entry_tree)
            and "native_evaluator_counter" in _identifier_names(entry_tree)
        )
        checks.add(
            "ENT-08-real-path-requires-supervisor",
            supervisor_gate,
            "real path gate references supervisor/scorer_loader/native counter and blocks"
            if supervisor_gate
            else "real-path gate incomplete",
        )

        native_lines = _native_import_lines(entry_tree)
        checks.add(
            "ENT-09-no-native-import",
            not native_lines,
            "entry never imports betelgeuze_engine_v2_native"
            if not native_lines
            else f"native import at lines {native_lines}",
        )

        # Per-call 60 s cap must be applied via min(60, remaining total) either
        # in the entry or in the adapter that wraps the supervisor.
        cap_sources = [entry_text]
        cap_trees = [entry_tree]
        if adapter is not None:
            cap_sources.append(adapter[1])
            cap_trees.append(adapter[2])
        cap_ok = False
        cap_pattern = re.compile(
            r"wall_seconds\s*=\s*[^\n]*"
            r"(SF1_MAX_CALL_WALL_SECONDS|60(?:\.0)?)"
            r"[^\n]*(min|-)",
            re.MULTILINE,
        )
        for text, tree in zip(cap_sources, cap_trees):
            min_calls = [
                call
                for call in _all_calls(tree)
                if _call_name(call) == "min"
                and any(
                    isinstance(argument, ast.Constant) and argument.value in (60, 60.0)
                    for argument in call.args
                )
            ]
            keyword_cap_calls = _calls_with_keywords(tree, keywords={"wall_seconds"})
            has_cap_constant = "SF1_MAX_CALL_WALL_SECONDS" in text
            if min_calls and keyword_cap_calls:
                cap_ok = True
            elif cap_pattern.search(text):
                cap_ok = True
            elif has_cap_constant and "min(" in text:
                cap_ok = True
        checks.add(
            "ENT-10-per-call-60s-hard-cap",
            cap_ok,
            "wall_seconds is bounded by min(60 s, remaining total budget)"
            if cap_ok
            else "60 s per-call hard cap not found in entry/adapter",
        )

        status_strings = set(entry_strings)
        if adapter is not None:
            status_strings |= _string_constants(adapter[2])
        missing_handled = [
            status
            for status in (
                "timeout",
                "memory_exceeded",
                "crashed",
                "protocol_error",
                "limits_unavailable",
            )
            if status not in status_strings
        ]
        checks.add(
            "ENT-11-supervisor-statuses-classified",
            not missing_handled,
            "all non-ok supervisor statuses are referenced"
            if not missing_handled
            else f"unreferenced statuses: {missing_handled}",
        )

    # ------------------------------------------------------------------
    # Adapter checks (Agent B)
    # ------------------------------------------------------------------
    adapter_text = ""
    adapter_tree: ast.Module | None = None
    if adapter is None:
        _missing(checks, "ADP", ADAPTER_MODULE)
    else:
        _, adapter_text, adapter_tree = adapter
        adapter_funcs = _functions(adapter_tree)
        adapter_classes = _classes(adapter_tree)
        adapter_names = _identifier_names(adapter_tree)

        checks.add(
            "ADP-01-blocked-error",
            "RealScorerCallBlockedError" in adapter_classes,
            "RealScorerCallBlockedError class present"
            if "RealScorerCallBlockedError" in adapter_classes
            else "RealScorerCallBlockedError class missing",
        )

        production = adapter_funcs.get("build_production_scorer_factory")
        production_ok = production is not None and {
            "supervisor",
            "scorer_loader",
        }.issubset(_function_params(production))
        checks.add(
            "ADP-02-production-factory",
            production_ok,
            "build_production_scorer_factory(supervisor, scorer_loader) present"
            if production_ok
            else "production factory missing or lacks supervisor/scorer_loader",
        )

        test_double = adapter_funcs.get("build_test_double_scorer_factory")
        test_double_ok = test_double is not None and {
            "request",
            "scorer",
            "supervisor",
            "authority_input_receipt_sha256",
            "expected_scorer_context_fingerprint_sha256",
        }.issubset(_function_params(test_double))
        checks.add(
            "ADP-03-test-double-factory",
            test_double_ok,
            "explicit build_test_double_scorer_factory present"
            if test_double_ok
            else "test-double factory missing or incomplete",
        )

        # Supervisor invocation must carry both wall_seconds and memory_bytes.
        invocation_ok = False
        invocation_detail = "no supervisor call with wall_seconds+memory_bytes"
        for text, tree in ((adapter_text, adapter_tree), (entry_text, entry_tree)):
            if tree is None:
                continue
            calls = _calls_with_keywords(
                tree, keywords={"wall_seconds", "memory_bytes"}
            )
            for call in calls:
                name = _call_name(call)
                if name == "run_supervised_call":
                    invocation_ok = True
                    invocation_detail = (
                        f"{name} called with wall_seconds+memory_bytes "
                        f"at line {call.lineno}"
                    )
                    break
                if "supervisor" not in name:
                    continue
                keywords = {kw.arg for kw in call.keywords if kw.arg}
                has_worker_args = len(call.args) >= 3 or {
                    "worker_module",
                    "worker_attr",
                }.issubset(keywords)
                if has_worker_args:
                    invocation_ok = True
                    invocation_detail = (
                        f"{name} called with module:attr worker args and "
                        f"wall_seconds+memory_bytes at line {call.lineno}"
                    )
                    break
            if invocation_ok:
                break
        checks.add("ADP-04-supervisor-invocation", invocation_ok, invocation_detail)

        worker_hook = (
            "run_supervised_call" in adapter_names
            or any(name.endswith("_worker") for name in adapter_funcs)
            or "worker_module" in adapter_names
            or "worker_attr" in adapter_names
        )
        checks.add(
            "ADP-05-supervisor-worker-contract",
            worker_hook,
            "adapter exposes an importable worker hook or calls run_supervised_call"
            if worker_hook
            else "no module:attr worker hook for separate-process supervision found",
        )

        pin_scope = adapter_text
        pin_scope += "\n" + entry_text
        pin_dir = root / "betelgeuze_engine_v2/docking"
        for extra in sorted(pin_dir.glob("external_real_scorer_*.py")):
            pin_scope += "\n" + extra.read_text(encoding="utf-8")
        missing_pins = [pin for pin in EXPECTED_PINS if pin not in pin_scope.lower()]
        checks.add(
            "ADP-06-expected-pins",
            not missing_pins,
            "native/Cargo.lock/scorer_v1.py hash prefixes pinned"
            if not missing_pins
            else f"missing expected pin prefixes: {missing_pins}",
        )

        adapter_native = _native_import_lines(adapter_tree)
        checks.add(
            "ADP-07-no-native-import",
            not adapter_native,
            "adapter never imports betelgeuze_engine_v2_native"
            if not adapter_native
            else f"native import at lines {adapter_native}",
        )

        checks.add(
            "ADP-08-test-double-explicit",
            "test_double" in adapter_text,
            "test-double seam is explicitly named and separate"
            if "test_double" in adapter_text
            else "test-double seam not identifiable",
        )

    # ------------------------------------------------------------------
    # Ledger / runner checks
    # ------------------------------------------------------------------
    if runner is None:
        _missing(checks, "RUN", RUNNER_MODULE)
    else:
        _, runner_text, runner_tree = runner
        runner_funcs = _functions(runner_tree)
        runner_strings = _string_constants(runner_tree)

        publish = runner_funcs.get("publish_result")
        overwrite_guard = False
        guard_detail = "publish_result not found"
        if publish is not None:
            publish_source = _function_source(runner_text, publish)
            marker = "_atomic_replace_json(path"
            index = publish_source.find(marker)
            before = publish_source if index < 0 else publish_source[:index]
            guard_patterns = (
                "already exists",
                "already published",
                "immutable",
                "overwrite",
                "RESULT_ALREADY",
            )
            guard_keywords = any(
                pattern.lower() in before.lower() for pattern in guard_patterns
            )
            result_exists_match = re.search(
                r"if\s+(?!claim_path\b)(?P<receiver>[A-Za-z_][A-Za-z0-9_.]*)"
                r"\.exists\(\)\s*:",
                before,
            )
            has_exists_raise = False
            if result_exists_match is not None:
                receiver = result_exists_match.group("receiver")
                after_match = before[result_exists_match.end() :]
                has_exists_raise = (
                    "claim" not in receiver and "raise " in after_match[:400]
                )
            if guard_keywords or has_exists_raise:
                overwrite_guard = True
                guard_detail = (
                    "publish_result checks for an existing result before writing"
                )
            else:
                guard_detail = "publish_result overwrites the result file without an immutability guard"
        checks.add("RUN-01-result-immutability", overwrite_guard, guard_detail)

        snapshot_function = runner_funcs.get("snapshot")
        snapshot_ok = snapshot_function is not None and {
            "entry_count",
            "used_approval_count",
            "state_counts",
            "failure_class_counts",
            "result_count",
        }.issubset(_string_constants(snapshot_function))
        checks.add(
            "RUN-02-ledger-snapshot-accounting",
            snapshot_ok,
            "snapshot exposes entries/approvals/states/failure-classes/results"
            if snapshot_ok
            else "snapshot accounting fields incomplete",
        )

        failure_classes_ok = all(
            name in runner_strings
            for name in ("FAILED_PRE_CALL", "FAILED_CALL", "FAILED_PERSISTENCE")
        )
        checks.add(
            "RUN-03-failure-classes",
            failure_classes_ok,
            "FAILED_PRE_CALL/FAILED_CALL/FAILED_PERSISTENCE present"
            if failure_classes_ok
            else "failure class constants missing",
        )

        checks.add(
            "RUN-04-approval-single-use",
            "APPROVAL_REUSED" in runner_strings
            and "CALL_LEDGER_DUPLICATE_CALL" in runner_strings,
            "single-use approval and duplicate-call codes present"
            if "APPROVAL_REUSED" in runner_strings
            else "approval single-use/duplicate codes missing",
        )

        # The ledger must not contain a retry loop around call reservation.
        retry_loop = any(
            isinstance(node, ast.While)
            for function in runner_funcs.values()
            for node in ast.walk(function)
            if function.name in {"reserve_call", "publish_result"}
        )
        checks.add(
            "RUN-05-no-ledger-retry",
            not retry_loop,
            "reserve_call/publish_result contain no retry loop"
            if not retry_loop
            else "retry loop found in reserve_call/publish_result",
        )

    # ------------------------------------------------------------------
    # Documentation checks
    # ------------------------------------------------------------------
    if not request_doc.is_file():
        _missing(checks, "DOC", REQUEST_DOC)
    else:
        text = request_doc.read_text(encoding="utf-8")
        old_reference = re.search(
            r"60\s*(?:s|sec|seconds)\s*(?:/|per\s*)call[^\n]*reference",
            text,
            re.IGNORECASE,
        )
        hard_cap = re.search(
            r"60\s*(?:s|sec|seconds)[^\n]*(hard[ -]?(?:cap|limit))", text, re.IGNORECASE
        )
        hard_cap = hard_cap or re.search(
            r"(hard[ -]?(?:cap|limit))[^\n]*60\s*(?:s|sec|seconds)", text, re.IGNORECASE
        )
        totals = "300" in text and ("4 GiB" in text or "4GiB" in text or "4 GB" in text)
        checks.add(
            "DOC-01-60s-hard-cap-wording",
            old_reference is None and hard_cap is not None and totals,
            "request doc states 60 s hard cap inside 300 s / 4 GiB and no 'reference' wording"
            if old_reference is None and hard_cap is not None and totals
            else (
                f"old_reference={bool(old_reference)}, hard_cap={bool(hard_cap)}, "
                f"totals={totals}"
            ),
        )

    if not qa_doc.is_file():
        _missing(checks, "DOC", QA_DOC)
    else:
        qa_text = qa_doc.read_text(encoding="utf-8")
        required_markers = (
            "60",
            "hard cap",
            "300",
            "4 GiB",
            "evaluator=104",
            "no real",
        )
        missing_markers = [
            marker
            for marker in required_markers
            if marker.lower() not in qa_text.lower()
        ]
        checks.add(
            "DOC-02-qa-report",
            not missing_markers,
            "Wave 6 QA report documents 60 s hard cap, 300 s/4 GiB, evaluator=104, and no real calls"
            if not missing_markers
            else f"missing QA doc markers: {missing_markers}",
        )

    failed = checks.failed()
    report = {
        "contract": AUDIT_CONTRACT,
        "scope": AUDIT_SCOPE,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "root": str(root),
        "evaluator": EVALUATOR,
        "limitations": LIMITATIONS,
        "files": hashes,
        "checks": checks.items,
        "summary": {
            "total": len(checks.items),
            "passed": len(checks.items) - len(failed),
            "failed": len(failed),
        },
        "failed_checks": [item["id"] for item in failed],
        "verdict": "PASS" if not failed else "FAIL",
        "exit_code": 0 if not failed else 1,
    }
    return report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Static R7 Wave 6 scoring-readiness audit (read-only, no execution): "
            "supervisor, entry, adapter, ledger immutability, accounting and 60 s cap."
        )
    )
    parser.add_argument("--root", default=".", help="repository root (default: .)")
    parser.add_argument("--json-out", help="write the audit report as JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        report = audit(Path(args.root))
    except (AuditError, OSError, ValueError) as exc:
        print(f"audit_wave6_scoring_readiness: ERROR: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return int(report["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
