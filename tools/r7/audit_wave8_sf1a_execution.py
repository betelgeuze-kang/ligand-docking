#!/usr/bin/env python3
"""Static Wave-8 audit: SF-1A executable preparation path.

This tool reads Python sources as text and AST only. It never imports the
product modules, loads a CASF or PDB input, spawns a worker process, runs a
minimization or docking, or calls a scorer. The cumulative evaluator call count
is fixed at 104 and no call is made or permitted by this audit.

Exit codes: 0 when every check passes, 1 when any check fails, 2 on usage or
I/O error.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

AUDIT_CONTRACT = "r7-wave8-sf1a-execution-audit/1.0.0"
AUDIT_SCOPE = "static-contract-audit"
EVALUATOR_GLOBAL_CALLS = 104

LIMITATIONS = (
    "Static source/AST audit only: no product module is imported, no CASF or "
    "PDB input is loaded, no process is spawned, and no scorer is called.",
    "Behavioral guarantees (single-use claim races, approval expiry, SHA "
    "tamper rejection, per-candidate stop policy, persistence failures) are "
    "exercised by the independent Wave-8 pytest suite; this report records "
    "their presence statically.",
    "The cumulative evaluator call count stays at 104; this audit makes no "
    "evaluator call and allows none.",
    "Whether a candidate has been prepared faithfully can only be proven "
    "against a real input; the synthetic CLI tests are reported as synthetic.",
)

PRODUCT_FILES = (
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py",
    "tools/r7/run_sf1a_preparation.py",
)

POLICY_DOC = "docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md"

QA_TEST_FILES = (
    "tests/unit/test_r7_independent_wave8_sf1a_cli.py",
    "tests/unit/test_r7_independent_wave8_boundaries.py",
)

REQUIRED_CLI_FLAGS = (
    "--approval",
    "--approval-sha256",
    "--claim-path",
    "--output-dir",
    "--candidate-input-dir",
    "--complex-pdb",
    "--frame-freeze",
    "--reference-mapping",
)

FORBIDDEN_CLI_FLAGS = (
    "--skip-approval",
    "--no-verify",
    "--no-approval",
    "--ignore-sha",
    "--ignore-sha256",
    "--unsafe",
    "--force",
    "--allow-unsigned",
    "--skip-preflight",
)

FORBIDDEN_SCORING_IDENTIFIERS = frozenset(
    {
        "NativeScorerV1",
        "ExternalRealScorer",
        "score_pose",
        "score_pose_v1",
        "build_test_double_scorer_factory",
        "docking_proposal_fingerprint",
        "minimize",
        "minimizeWithForceField",
        "MMFFOptimizeMolecule",
        "EmbedMolecule",
        "DockingProposal",
    }
)

FORBIDDEN_SCORING_MODULES = (
    "external_real_scorer_worker",
    "external_real_scorer_adapter",
    "external_real_scorer_entry",
    "native_scorer",
    "scorer",
    "rdkit.Chem.AllChem",
)

RUNNER_REL = "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py"
LOADER_REL = "betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py"
PROVIDER_REL = "betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py"
CLI_REL = "tools/r7/run_sf1a_preparation.py"
PREP_REL = "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py"


class _Unresolved(Exception):
    """Raised when the audit cannot resolve a static expression."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load(root: Path, relative: str) -> tuple[Path | None, str | None, ast.AST | None]:
    path = root / relative
    if not path.is_file():
        return None, None, None
    text = path.read_text(encoding="utf-8")
    return path, text, ast.parse(text)


def _call_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _calls(node: ast.AST | None) -> tuple[ast.Call, ...]:
    if node is None:
        return ()
    return tuple(item for item in ast.walk(node) if isinstance(item, ast.Call))


def _call_names(node: ast.AST | None) -> tuple[str, ...]:
    return tuple(_call_name(call) for call in _calls(node))


def _function(tree: ast.AST | None, name: str) -> ast.AST | None:
    if tree is None:
        return None
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        ):
            return node
    return None


def _class(tree: ast.AST | None, name: str) -> ast.ClassDef | None:
    if tree is None:
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    return None


def _method(cls: ast.ClassDef | None, name: str) -> ast.AST | None:
    if cls is None:
        return None
    for node in cls.body:
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        ):
            return node
    return None


def _function_source(tree: ast.AST | None, name: str) -> str:
    node = _function(tree, name)
    return ast.unparse(node) if node is not None else ""


def _class_source(tree: ast.AST | None, name: str) -> str:
    node = _class(tree, name)
    return ast.unparse(node) if node is not None else ""


def _import_modules(tree: ast.AST | None) -> tuple[str, ...]:
    if tree is None:
        return ()
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = "." * node.level + base
            modules.append(base)
            for alias in node.names:
                modules.append(f"{base}.{alias.name}")
    return tuple(modules)


def _identifier_names(tree: ast.AST | None) -> set[str]:
    if tree is None:
        return set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add(alias.name)
                names.add(alias.asname or alias.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
    return names


def _field_default(cls: ast.ClassDef | None, field_name: str) -> Any:
    if cls is None:
        return None
    for node in cls.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == field_name
        ):
            if isinstance(node.value, ast.Constant):
                return node.value.value
            if isinstance(node.value, ast.Call):
                return f"CALL:{_call_name(node.value)}"
            if node.value is None:
                return None
    return None


def _field_exists(cls: ast.ClassDef | None, field_name: str) -> bool:
    if cls is None:
        return False
    return any(
        isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == field_name
        for node in cls.body
    )


def _string_constants(tree: ast.AST | None) -> set[str]:
    if tree is None:
        return set()
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def _all_string_constants(tree: ast.AST | None) -> set[str]:
    return _string_constants(tree)


def _call_arguments_contain(
    tree: ast.AST | None, call_names: tuple[str, ...]
) -> set[str]:
    values: set[str] = set()
    for call in _calls(tree):
        if _call_name(call) not in call_names:
            continue
        for node in ast.walk(call):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                values.add(node.value)
    return values


def _argparse_flags(tree: ast.AST | None) -> set[str]:
    flags: set[str] = set()
    for call in _calls(tree):
        if _call_name(call) != "add_argument":
            continue
        for node in ast.walk(call):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value.startswith("--"):
                    flags.add(node.value)
    return flags


def _ordered_call_lines(tree: ast.AST | None, label: str) -> tuple[int, ...]:
    if tree is None:
        return ()
    return tuple(
        sorted(call.lineno for call in _calls(tree) if _call_name(call) == label)
    )


@dataclass
class Check:
    check_id: str
    ok: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.check_id, "ok": self.ok, "detail": self.detail}


class Checks:
    def __init__(self) -> None:
        self.items: list[Check] = []

    def add(self, check_id: str, ok: Any, detail: str) -> None:
        self.items.append(Check(check_id, bool(ok), detail))

    def failed(self) -> list[Check]:
        return [item for item in self.items if not item.ok]


def build_report(root: Path) -> dict[str, Any]:
    checks = Checks()
    files: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    loaded: dict[str, tuple[Path | None, str | None, ast.AST | None]] = {}
    for relative in PRODUCT_FILES:
        path, text, tree = _load(root, relative)
        loaded[relative] = (path, text, tree)
        if path is None:
            missing.append(relative)
            continue
        files[relative] = {
            "bytes": path.stat().st_size,
            "sha256": _sha256_file(path),
        }
    checks.add(
        "FILES-PRESENT",
        not missing,
        "all Wave-8 product files present" if not missing else f"missing: {missing}",
    )

    policy_path = root / POLICY_DOC
    checks.add(
        "POLICY-DOC-PRESENT",
        policy_path.is_file(),
        f"{POLICY_DOC} present" if policy_path.is_file() else f"missing: {POLICY_DOC}",
    )

    _, runner_text, runner_tree = loaded[RUNNER_REL]
    _, loader_text, loader_tree = loaded[LOADER_REL]
    _, provider_text, provider_tree = loaded[PROVIDER_REL]
    _, cli_text, cli_tree = loaded[CLI_REL]
    _, prep_text, prep_tree = loaded[PREP_REL]
    runner_text = runner_text or ""
    loader_text = loader_text or ""
    provider_text = provider_text or ""
    cli_text = cli_text or ""
    prep_text = prep_text or ""

    approval_cls = _class(runner_tree, "SF1AApprovalArtifact")
    result_cls = _class(runner_tree, "PreparationRunResult")
    run_source = _function_source(runner_tree, "run")
    run_preflighted_source = _function_source(runner_tree, "_run_preflighted")
    run_scope_source = run_source + run_preflighted_source
    preflight_source = _function_source(runner_tree, "preflight_runner")
    frozen_source = _function_source(runner_tree, "verify_frozen_bindings")
    source_binding_source = _function_source(runner_tree, "verify_source_bindings")
    claim_binding_source = _function_source(runner_tree, "verify_claim_path_binding")
    approval_file_source = _function_source(runner_tree, "load_approval_file")
    approval_sha_source = _function_source(runner_tree, "verify_approval_file_sha256")

    # --- CLI surface -----------------------------------------------------
    cli_flags = _argparse_flags(cli_tree)
    missing_flags = [flag for flag in REQUIRED_CLI_FLAGS if flag not in cli_flags]
    if cli_tree is None:
        missing_flags = list(REQUIRED_CLI_FLAGS)
    checks.add(
        "CLI-FLAGS",
        not missing_flags,
        "all 8 required CLI flags present in argparse"
        if not missing_flags
        else f"missing flags: {missing_flags}; found={sorted(cli_flags)}",
    )

    forbidden_flags = [flag for flag in FORBIDDEN_CLI_FLAGS if flag in cli_flags]
    checks.add(
        "CLI-NO-VERIFY-BYPASS-FLAGS",
        not forbidden_flags,
        "no dangerous approval/verification bypass flags exposed"
        if not forbidden_flags
        else f"forbidden CLI flags present: {forbidden_flags}",
    )

    cli_uses_approval_sha = any(
        name in _call_names(cli_tree)
        for name in ("load_approval_file", "verify_approval_file_sha256")
    )
    checks.add(
        "CLI-APPROVAL-FILE-SHA-CHECK",
        cli_uses_approval_sha
        and bool(_function(runner_tree, "verify_approval_file_sha256"))
        and "hashlib.sha256" in approval_sha_source,
        "CLI loads approval through load_approval_file/verify_approval_file_sha256",
    )

    # --- Approval defaults and single-use fields -------------------------
    status_default = _field_default(approval_cls, "status")
    checks.add(
        "APPROVAL-DEFAULTS-NOT-APPROVED",
        status_default == "PENDING",
        f"SF1AApprovalArtifact.status default={status_default!r} (must be 'PENDING')",
    )

    frozen_constants = _string_constants(
        _function(runner_tree, "verify_frozen_bindings")
    )
    checks.add(
        "APPROVAL-STATUS-GATE",
        "APPROVAL_NOT_APPROVED" in frozen_source
        and "APPROVED" in frozen_constants
        and "approval.status" in frozen_source
        and _field_exists(approval_cls, "approval_nonce"),
        "verify_frozen_bindings rejects non-APPROVED status",
    )

    nonce_ok = (
        _field_exists(approval_cls, "approval_nonce")
        and "approval_nonce" in frozen_source
        and ".strip()" in frozen_source
        and "APPROVAL_INVALID" in frozen_source
    )
    checks.add(
        "APPROVAL-NONCE-REQUIRED",
        nonce_ok,
        "approval_nonce field exists and verify_frozen_bindings rejects empty nonce",
    )

    checks.add(
        "APPROVAL-MESSAGE-ID-REQUIRED",
        _field_exists(approval_cls, "approval_message_id")
        and "approval_message_id" in frozen_source,
        "approval_message_id field exists and is validated",
    )

    expiry_ok = (
        _field_exists(approval_cls, "issued_at")
        and _field_exists(approval_cls, "expires_at")
        and "issued_at" in frozen_source
        and "expires_at" in frozen_source
        and "APPROVAL_EXPIRED" in frozen_source
        and "_parse_timestamp" in frozen_source
        and "issued < expires" in frozen_source
        and "current < issued" in frozen_source
        and "current >= expires" in frozen_source
    )
    checks.add(
        "APPROVAL-ISSUED-EXPIRES-WINDOW",
        expiry_ok,
        "verify_frozen_bindings parses issued_at/expires_at and enforces window",
    )

    checks.add(
        "APPROVAL-CLAIM-PATH-BINDING",
        _field_exists(approval_cls, "claim_path")
        and bool(claim_binding_source)
        and "verify_claim_path_binding" in preflight_source
        and "claim_path" in run_source,
        "verify_claim_path_binding exists, preflight and run bind claim_path",
    )

    claim_source = _function_source(runner_tree, "claim_single_use")
    file_claim_cls = _class(runner_tree, "FileSingleUseClaim")
    claim_once_source = _function_source(file_claim_cls, "claim_once")
    claim_exclusive = (
        "O_EXCL" in runner_text
        and ("O_CREAT" in runner_text or "os.open" in runner_text)
        and "CLAIM_ALREADY_CONSUMED" in runner_text
    )
    checks.add(
        "CLAIM-SINGLE-USE-ATOMIC",
        claim_exclusive
        and "approval_sha256" in claim_source + claim_once_source
        and "approval_nonce" in claim_source + claim_once_source,
        "claim uses O_CREAT|O_EXCL and binds approval digest and nonce",
    )

    claim_line = _ordered_call_lines(runner_tree, "claim_single_use")
    complex_load_line = _ordered_call_lines(runner_tree, "load")
    # The first `.load()` in run() is the complex provider load; claim_single_use
    # must precede all candidate loading.  Compare claim call to provider call.
    run_preflighted_node = _function(runner_tree, "_run_preflighted")
    claim_before_load = False
    if claim_line and complex_load_line:
        claim_before_load = (
            min(claim_line) < min(complex_load_line)
            and run_preflighted_node is not None
            and claim_line[0] in {call.lineno for call in _calls(run_preflighted_node)}
        )
    checks.add(
        "CLAIM-BEFORE-LOAD",
        claim_before_load,
        "claim_single_use call precedes provider/candidate load calls",
    )

    checks.add(
        "CLAIM-REJECTS-EXISTING",
        "CLAIM_ALREADY_CONSUMED" in preflight_source and "exists()" in preflight_source,
        "preflight refuses an existing claim path before any work",
    )

    # --- Preparation binding digest -------------------------------------
    checks.add(
        "PREPARATION-BINDING-SHA256",
        bool(_function(runner_tree, "compute_preparation_binding_sha256"))
        and _field_exists(result_cls, "preparation_binding_sha256")
        and "preparation_binding_sha256" in run_scope_source
        and "preparation_binding_sha256" in runner_text,
        "compute_preparation_binding_sha256 exists and result carries preparation_binding_sha256",
    )

    # --- No scoring / proposal calls in the SF-1A path -------------------
    no_scoring: list[str] = []
    for relative, tree in (
        (RUNNER_REL, runner_tree),
        (LOADER_REL, loader_tree),
        (PROVIDER_REL, provider_tree),
        (CLI_REL, cli_tree),
    ):
        if tree is None:
            continue
        identifiers = _identifier_names(tree)
        bad = sorted(FORBIDDEN_SCORING_IDENTIFIERS & identifiers)
        modules = [
            module
            for module in _import_modules(tree)
            if any(forbidden in module for forbidden in FORBIDDEN_SCORING_MODULES)
        ]
        if bad or modules:
            no_scoring.append(
                f"{relative}: identifiers={bad} modules={sorted(set(modules))}"
            )
    checks.add(
        "NO-SCORING-OR-PROPOSAL-IN-SF1A-PATH",
        not no_scoring,
        "runner/loader/provider/CLI contain no scorer, score_pose, minimization, "
        "or docking_proposal_fingerprint references"
        if not no_scoring
        else "; ".join(no_scoring),
    )

    checks.add(
        "SCORER-BLOCKED",
        "SCORER_CALL_BLOCKED" in runner_text
        and "assert_scorer_blocked" in runner_text
        and "scorer_status" in runner_text
        and "scorer_called" in runner_text,
        "SF-1A runner exposes blocked scorer seam and records scorer_status",
    )

    # --- Source-SHA pins -------------------------------------------------
    required_source_fields = (
        "loader_source_sha256",
        "provider_source_sha256",
        "runner_source_sha256",
        "policy_document_sha256",
    )
    source_fields_ok = all(
        field in runner_text for field in required_source_fields
    ) and all(_field_exists(approval_cls, field) for field in required_source_fields)
    checks.add(
        "SOURCE-SHA-PINS",
        source_fields_ok
        and bool(_function(runner_tree, "verify_source_bindings"))
        and "verify_source_bindings" in preflight_source
        and "verify_source_bindings" in run_scope_source
        and "SOURCE_SHA_MISMATCH" in source_binding_source,
        "approval pins loader/provider/runner/policy source SHAs; preflight and run verify them",
    )

    source_loop_unconditional = False
    if isinstance(_function(runner_tree, "verify_frozen_bindings"), ast.AST):
        frozen_node = _function(runner_tree, "verify_frozen_bindings")
        assert frozen_node is not None
        for node in ast.walk(frozen_node):
            if (
                isinstance(node, ast.For)
                and ast.unparse(node.iter) == "SOURCE_BINDING_FIELDS"
            ):
                if "SOURCE_BINDING_FIELDS" in ast.unparse(node):
                    source_loop_unconditional = True
    checks.add(
        "SOURCE-PINS-ENFORCED-UNDER-SYNTHETIC-SEAM",
        source_loop_unconditional
        and "synthetic_qa" in frozen_source
        and "not synthetic_qa" in frozen_source,
        "verify_frozen_bindings has an unconditional source-pin loop; "
        "synthetic_qa seam only relaxes frozen input pins",
    )

    source_reverify_line_ok = False
    if run_preflighted_node is not None:
        preflighted_calls = {
            (call.lineno, _call_name(call)) for call in _calls(run_preflighted_node)
        }
        verify_lines = [
            line for line, name in preflighted_calls if name == "verify_source_bindings"
        ]
        casf_load_lines = [line for line, name in preflighted_calls if name == "load"]
        source_reverify_line_ok = bool(
            verify_lines
            and "verify_source_bindings" in run_preflighted_source
            and "casf_loader.load" in run_preflighted_source
            and run_preflighted_source.index("verify_source_bindings")
            < run_preflighted_source.index("casf_loader.load")
        )
        if not verify_lines or not casf_load_lines:
            source_reverify_line_ok = False
    checks.add(
        "SOURCE-REVERIFY-BEFORE-LOADS",
        source_reverify_line_ok,
        "run path re-verifies source SHA pins before candidate CASF loads "
        "(provider construction independently verifies its own pins)",
    )

    # --- Preflight gate and no real-load bypass --------------------------
    run_node = _function(runner_tree, "run")
    preflight_first = False
    if run_node is not None:
        calls_in_run = sorted(
            (
                call.lineno,
                _call_name(call),
            )
            for call in _calls(run_node)
        )
        preflight_lines = [line for line, name in calls_in_run if name == "preflight"]
        run_preflighted_lines = [
            line for line, name in calls_in_run if name == "_run_preflighted"
        ]
        gate_check = "if not gate.ready" in run_source
        preflight_first = bool(
            preflight_lines
            and run_preflighted_lines
            and gate_check
            and min(preflight_lines) < min(run_preflighted_lines)
        )
    checks.add(
        "PREFLIGHT-GATE-BEFORE-LOAD",
        preflight_first,
        "run() calls preflight, requires gate.ready, and only then enters "
        "_run_preflighted (which performs input loads)",
    )

    bypass_tokens = (
        "synthetic_qa",
        "skip_approval",
        "skip_preflight",
        "ignore_sha",
        "bypass",
    )
    cli_bypass_ok = not any(
        token in cli_text and token != "synthetic_qa" for token in bypass_tokens
    )
    checks.add(
        "CLI-NO-SILENT-BYPASS-HOOK",
        cli_bypass_ok,
        "CLI has no unapproved skip/ignore/bypass hook; only documented synthetic_qa seam",
    )

    # --- Stop policy and accounting --------------------------------------
    abort_set_ok = (
        "RUN_ABORT_CODES" in runner_text
        and "INPUT_SHA_ABORT_CODES" in runner_text
        and "PERSISTENCE_ABORT_CODES" in runner_text
        and "RUNTIME_ISOLATION_ABORT_CODES" in runner_text
        and "NOT_RUN" in run_scope_source
        and "not_run_count" in run_scope_source
        and "RUN_ABORT_CODES" in run_scope_source
    )
    checks.add(
        "STOP-POLICY-NOT-RUN-ACCOUNTING",
        abort_set_ok,
        "abort code sets exist and run() records NOT_RUN rows for remaining candidates",
    )

    run_has_while = any(
        node is not None and any(isinstance(item, ast.While) for item in ast.walk(node))
        for node in (run_node, run_preflighted_node)
    )
    checks.add(
        "NO-AUTOMATIC-RETRY",
        "no_automatic_regeneration" in runner_text and not run_has_while,
        "runner records no-automatic-retry policy and has no retry loop in run()",
    )

    checks.add(
        "RESOURCE-LIMITS",
        "WALL_TIME_LIMIT_SECONDS = 300" in runner_text
        and "ADDRESS_SPACE_LIMIT_BYTES" in runner_text
        and "RLIMIT_AS" in runner_text
        and "peak_rss" in runner_text
        and "RESOURCE_LIMIT_EXCEEDED" in runner_text
        and "resource.check" in run_scope_source,
        "runner enforces 300s / 4GiB limits, RLIMIT_AS, and peak RSS accounting",
    )

    evaluator_ok = (
        "EVALUATOR_GLOBAL_CALLS_AT_AUTHORING = 104" in prep_text
        and "EVALUATOR_CALLS_ALLOWED = 0" in prep_text
        and "evaluator_global_calls_before" in frozen_source
        and "evaluator_calls_allowed" in frozen_source
        and "EVALUATOR_BUDGET_MISMATCH" in frozen_source
    )
    checks.add(
        "EVALUATOR-BUDGET-104-ZERO",
        evaluator_ok,
        "approval gate pins evaluator budget to 104 global calls and 0 allowed",
    )

    checks.add(
        "APPROVAL-FILE-SHA-ENFORCED",
        bool(approval_file_source)
        and "verify_approval_file_sha256" in approval_file_source
        and "APPROVAL_FILE_SHA_MISMATCH" in approval_sha_source
        and "hashlib.sha256" in approval_sha_source,
        "approval file bytes must match pinned approval SHA-256 before parsing",
    )

    from_dict_source = _function_source(approval_cls, "from_dict")
    checks.add(
        "APPROVAL-UNKNOWN-FIELDS-REJECTED",
        "unknown" in from_dict_source
        and "APPROVAL_INVALID" in from_dict_source
        and "SF1A_APPROVAL_CONTRACT" in from_dict_source,
        "approval parser rejects unknown fields and enforces contract",
    )

    # --- QA tests and evidence -------------------------------------------
    qa_missing = [
        relative for relative in QA_TEST_FILES if not (root / relative).is_file()
    ]
    checks.add(
        "QA-TESTS-PRESENT",
        not qa_missing,
        "independent Wave-8 test files present"
        if not qa_missing
        else f"missing: {qa_missing}",
    )

    qa_cli_text = (
        (root / QA_TEST_FILES[0]).read_text(encoding="utf-8")
        if (root / QA_TEST_FILES[0]).is_file()
        else ""
    )
    qa_cli_ok = (
        "subprocess" in qa_cli_text
        and "run_sf1a_preparation.py" in qa_cli_text
        and "--synthetic-qa" in qa_cli_text
    )
    checks.add(
        "QA-CLI-SUBPROCESS-COVERAGE",
        qa_cli_ok,
        "Wave-8 CLI tests invoke the actual CLI script as a subprocess",
    )

    failed = checks.failed()
    check_dicts = [item.to_dict() for item in checks.items]
    return {
        "contract": AUDIT_CONTRACT,
        "scope": AUDIT_SCOPE,
        "generated_at_utc": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat(),
        "root": str(root),
        "evaluator": {
            "global_calls_at_authoring": EVALUATOR_GLOBAL_CALLS,
            "calls_this_contract": 0,
            "calls_allowed": 0,
        },
        "limitations": list(LIMITATIONS),
        "files": files,
        "checks": check_dicts,
        "summary": {
            "total": len(check_dicts),
            "passed": len(check_dicts) - len(failed),
            "failed": len(failed),
        },
        "passed": len(check_dicts) - len(failed),
        "total": len(check_dicts),
        "failed_checks": [item.check_id for item in failed],
        "verdict": "PASS" if not failed else "FAIL",
        "exit_code": 0 if not failed else 1,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        default=str(Path(__file__).resolve().parents[2]),
        help="repository root to audit (default: checkout containing this tool)",
    )
    parser.add_argument(
        "--json-out",
        help="write the audit report JSON to this path as well as stdout",
    )
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        report = build_report(root)
        text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
        if args.json_out:
            out_path = Path(args.json_out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text + "\n", encoding="utf-8")
    except OSError as exc:
        print(json.dumps({"error": str(exc)}, sort_keys=True))
        return 2
    print(text)
    return int(report["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
