#!/usr/bin/env python3
"""Static Wave-9 audit: frozen names, dual identities, isolation and limits.

This tool reads Python sources as text and AST only. It never imports the
product modules, loads a CASF or PDB input, spawns a worker, runs a
minimization/docking, or calls NativeScorerV1. The cumulative evaluator call
count stays 104; this audit makes no call and permits none.

Exit codes: 0 when every check passes, 1 when any check fails, 2 on usage or
I/O error.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

AUDIT_CONTRACT = "r7-wave9-independent-audit/1.0.0"
AUDIT_SCOPE = "static-contract-audit"
EVALUATOR_GLOBAL_CALLS = 104

PRODUCT_FILES = (
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_worker.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py",
    "betelgeuze_engine_v2/docking/scorer_resource_supervisor.py",
    "tools/r7/run_sf1a_preparation.py",
)

DOCS = (
    "docs/r7/R7-INDEPENDENT-QA-WAVE9.md",
    "docs/r7/R7-SF-1A-PREPARATION-RUNNER.md",
    "docs/r7/R7-1GPK-CASF-LOADER-AND-PROVIDER.md",
)

QA_TESTS = (
    "tests/unit/test_r7_independent_wave9_fixtures.py",
    "tests/unit/test_r7_independent_wave9_loader.py",
    "tests/unit/test_r7_independent_wave9_mapping.py",
    "tests/unit/test_r7_independent_wave9_nonqa_boundaries.py",
    "tests/unit/test_r7_independent_wave9_cli_e2e.py",
    "tests/unit/test_r7_independent_wave9_preservation.py",
    "tests/unit/test_r7_independent_wave8_sf1a_cli.py",
)

FORBIDDEN_SCORING_IDENTIFIERS = (
    "NativeScorerV1",
    "run_authenticated_scorer_v1_guided_search",
    "generate_bounded_docking_proposals",
    "minimizeWithForceField",
    "MMFFOptimizeMolecule",
    "EmbedMolecule",
    "DockingProposal",
)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read(root: Path, relative: str) -> str | None:
    try:
        return (root / relative).read_text(encoding="utf-8")
    except OSError:
        return None


def _module_text(root: Path, relative: str) -> str | None:
    path = root / relative
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8")


def _parse(source: str | None) -> ast.Module | None:
    if source is None:
        return None
    try:
        return ast.parse(source)
    except SyntaxError:
        return None


def _const_eval(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.BinOp):
        left, right = _const_eval(node.left), _const_eval(node.right)
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Div):
            return left / right
    if isinstance(node, ast.Dict):
        keys = [_const_eval(key) for key in node.keys if key is not None]
        values = [_const_eval(value) for value in node.values]
        return dict(zip(keys, values))
    if isinstance(node, ast.List):
        return [_const_eval(value) for value in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_const_eval(value) for value in node.elts)
    if isinstance(node, ast.Set):
        return {_const_eval(value) for value in node.elts}
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_const_eval(node.operand)
    raise ValueError("not a constant expression")


def _constant(source: str | None, name: str) -> Any:
    tree = _parse(source)
    if tree is None:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    try:
                        return _const_eval(node.value)
                    except (TypeError, ValueError):
                        return None
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
            and node.value is not None
        ):
            try:
                return _const_eval(node.value)
            except (TypeError, ValueError):
                return None
    return None


def _has_identifier(source: str | None, identifier: str) -> bool:
    tree = _parse(source)
    if tree is None:
        return False
    return any(
        isinstance(node, ast.Name)
        and node.id == identifier
        or isinstance(node, ast.Attribute)
        and node.attr == identifier
        or isinstance(node, ast.keyword)
        and node.arg == identifier
        for node in ast.walk(tree)
    )


def _string_values(source: str | None) -> set[str]:
    tree = _parse(source)
    if tree is None:
        return set()
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def _function_source(source: str | None, name: str) -> str:
    tree = _parse(source)
    if tree is None:
        return ""
    for node in tree.body:
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        ):
            return ast.get_source_segment(source, node) or ""
    return ""


def _class_source(source: str | None, name: str) -> str:
    tree = _parse(source)
    if tree is None:
        return ""
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return ast.get_source_segment(source, node) or ""
    return ""


def _method_source(source: str | None, class_name: str, method_name: str) -> str:
    tree = _parse(source)
    if tree is None:
        return ""
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for statement in node.body:
                if (
                    isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and statement.name == method_name
                ):
                    return ast.get_source_segment(source, statement) or ""
    return ""


def _field_exists(source: str | None, class_name: str, field_name: str) -> bool:
    tree = _parse(source)
    if tree is None:
        return False
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for statement in node.body:
                if isinstance(statement, ast.AnnAssign) and isinstance(
                    statement.target, ast.Name
                ):
                    if statement.target.id == field_name:
                        return True
    return False


def _flags(source: str | None) -> set[str]:
    values = _string_values(source)
    return {value for value in values if value.startswith("--")}


def _check(check_id: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"id": check_id, "ok": bool(ok), "detail": detail}


def combined_test_terms_source(qa_text: dict[str, str]) -> str:
    return "\n".join(qa_text.values())


def build_report(root: Path) -> dict[str, Any]:
    files: dict[str, str] = {}
    for relative in PRODUCT_FILES + DOCS + QA_TESTS:
        path = root / relative
        files[relative] = _sha256_file(path) if path.is_file() else "MISSING"

    missing = [name for name, digest in files.items() if digest == "MISSING"]
    prep = _read(root, PRODUCT_FILES[0])
    runner = _read(root, PRODUCT_FILES[1])
    worker = _read(root, PRODUCT_FILES[2])
    loader = _read(root, PRODUCT_FILES[3])
    provider = _read(root, PRODUCT_FILES[4])
    supervisor = _read(root, PRODUCT_FILES[5])
    cli = _read(root, PRODUCT_FILES[6])
    qa_text = {name: _read(root, name) or "" for name in QA_TESTS}
    combined_qa = "\n".join(qa_text.values())

    checks: list[dict[str, Any]] = []
    checks.append(_check("W9-FILES-PRESENT", not missing, f"missing={missing}"))

    frozen_names = _constant(prep, "FROZEN_CASF_CANDIDATE_FILENAMES")
    expected_items = {
        "1gpk_159": "1gpk_159",
        "1gpk_182": "1gpk_182",
        "1gpk_194": "1gpk_194",
        "1gpk_231": "1gpk_231",
    }
    checks.append(
        _check(
            "W9-FROZEN-FILENAMES-EXTENSIONLESS",
            frozen_names == expected_items
            and not any(".pickle" in value for value in expected_items.values()),
            f"filenames={frozen_names}",
        )
    )

    rev7 = _constant(prep, "REFERENCE_MAPPING_SHA256")
    artifact = _constant(prep, "REFERENCE_MAPPING_ARTIFACT_SHA256")
    checks.append(
        _check(
            "W9-DUAL-IDENTITY-CONSTANTS",
            isinstance(rev7, str)
            and isinstance(artifact, str)
            and len(rev7) == 64
            and len(artifact) == 64
            and rev7 != artifact,
            f"rev7={rev7} artifact={artifact}",
        )
    )

    approval_fields = _field_exists(
        runner, "SF1AApprovalArtifact", "reference_mapping_sha256"
    ) and _field_exists(
        runner, "SF1AApprovalArtifact", "reference_mapping_artifact_sha256"
    )
    checks.append(
        _check(
            "W9-APPROVAL-DUAL-IDENTITY-FIELDS",
            approval_fields
            and "reference_mapping_artifact_sha256 == approval.reference_mapping_sha256"
            in (runner or ""),
            "approval has both identity fields and rejects equality",
        )
    )
    checks.append(
        _check(
            "W9-PROVIDER-REJECTS-IDENTITY-REUSE",
            "reference_mapping_artifact_sha256" in (provider or "")
            and "reference_mapping_sha256" in (provider or "")
            and "must be distinct" in (provider or ""),
            "provider rejects reusing REV7 digest as artifact SHA",
        )
    )

    load_source = _method_source(loader, "RealCASFLoader", "load")
    verify_position = load_source.find("_verify_runtime_and_isolation")
    read_position = load_source.find("_read_pinned")
    checks.append(
        _check(
            "W9-LOADER-ISOLATION-BEFORE-READ",
            verify_position >= 0
            and read_position >= 0
            and verify_position < read_position
            and "bwrap" in (loader or ""),
            f"verify_position={verify_position} read_position={read_position}",
        )
    )

    checks.append(
        _check(
            "W9-CLI-SUPERVISED-EXECUTION",
            "execute_supervised_cli" in (cli or "")
            and "run_supervised_call" in (supervisor or "")
            and "os.killpg" in (supervisor or "")
            and "SIGKILL" in (supervisor or ""),
            "CLI uses supervising parent; parent kills process group",
        )
    )
    checks.append(
        _check(
            "W9-CLI-WALL-FLAGS",
            "--wall-seconds" in _flags(cli)
            and "--synthetic-qa" in _flags(cli)
            and _constant(cli, "DEFAULT_WALL_SECONDS") == 300.0
            and _constant(cli, "MAX_WALL_SECONDS") == 300.0,
            f"flags={sorted(_flags(cli))}",
        )
    )
    checks.append(
        _check(
            "W9-SUPERVISOR-TIMEOUT-NO-RETRY",
            "wall_limit_seconds" in (supervisor or "")
            and "retry_allowed" in (supervisor or "")
            and "timeout" in (supervisor or "")
            and "attempts" in (supervisor or ""),
            "supervisor records timeout, attempts and no retry",
        )
    )
    checks.append(
        _check(
            "W9-RLIMIT-AS-4GIB",
            _constant(runner, "ADDRESS_SPACE_LIMIT_BYTES") == 4 * 1024 * 1024 * 1024
            and "ADDRESS_SPACE_LIMIT_UNAVAILABLE" in (runner or "")
            and "enforce_address_space_limit=True" in (worker or "")
            and "apply_address_space_limit" in (runner or ""),
            "4 GiB RLIMIT_AS with pre-load failure refusal",
        )
    )
    checks.append(
        _check(
            "W9-CLI-RLIMIT-FAILURE-EXIT-8",
            "ADDRESS_SPACE_LIMIT_UNAVAILABLE" in (cli or "")
            and "EXIT_LIMITS_UNAVAILABLE" in (cli or ""),
            "CLI maps limit-application failure to the limits-unavailable exit",
        )
    )
    checks.append(
        _check(
            "W9-SYNTHETIC-DELAY-SCOPED",
            "SYNTHETIC_DELAY_ENV" in (worker or "")
            and "args.synthetic_qa" in (worker or "")
            and "SF1A_SYNTHETIC_DELAY_SECONDS" in (worker or "")
            and "SYNTHETIC_DELAY_INVALID" in (worker or ""),
            "delay hook requires synthetic_qa and validates finite non-negative",
        )
    )
    checks.append(
        _check(
            "W9-NO-SCORER-IDENTIFIERS-IN-PRODUCT",
            all(
                not _has_identifier(product, identifier)
                for product in (prep, runner, worker, loader, provider, cli)
                for identifier in FORBIDDEN_SCORING_IDENTIFIERS
            ),
            "no SF-1B/SF-1C/scorer/minimization identifiers in product AST",
        )
    )
    checks.append(
        _check(
            "W9-EVALUATOR-BUDGET-104-ZERO",
            _constant(prep, "EVALUATOR_GLOBAL_CALLS_AT_AUTHORING") == 104
            and _constant(prep, "EVALUATOR_CALLS_THIS_CONTRACT") == 0
            and _constant(prep, "EVALUATOR_CALLS_ALLOWED") == 0,
            "evaluator calls 104/0/0 unchanged",
        )
    )

    expected_denominators = {
        "COPY_EQUIVALENCE_UNVERIFIED": 71,
        "EXCLUDED_REFERENCE_ALIAS": 10,
        "PRIMARY": 135,
        "SENSITIVITY_MAPPING_AMBIGUOUS": 126,
        "UNIQUENESS_UNVERIFIED": 28,
    }
    try:
        stats = json.loads(
            (root / "r7-evidence/r7-1a3b-rev7/stats.json").read_text(encoding="utf-8")
        )
        rows_counts = stats.get("eligibility_counts_rows")
        selection_counts = stats.get("eligibility_counts_selection")
    except (OSError, ValueError):
        rows_counts = None
        selection_counts = None
    wave4_doc = _read(root, "docs/r7/R7-INDEPENDENT-QA-WAVE4.md") or ""
    checks.append(
        _check(
            "W9-FAILURE-DENOMINATORS-UNCHANGED",
            rows_counts == expected_denominators
            and selection_counts == expected_denominators
            and "Denominator accounted 370/370." in wave4_doc
            and "`PRIMARY` 135" in wave4_doc
            and "`SENSITIVITY_MAPPING_AMBIGUOUS` 126" in wave4_doc
            and "`UNIQUENESS_UNVERIFIED` 28" in wave4_doc
            and "`COPY_EQUIVALENCE_UNVERIFIED` 71" in wave4_doc
            and "`EXCLUDED_REFERENCE_ALIAS` 10" in wave4_doc,
            f"rows={rows_counts} selection={selection_counts}",
        )
    )
    checks.append(
        _check(
            "W9-CLAIM-REUSE-AND-OVERWRITE-REFUSAL",
            "CLAIM_ALREADY_CONSUMED" in (runner or "")
            and "CLAIM_ALREADY_CONSUMED" in combined_test_terms_source(qa_text)
            and "OUTPUT_DIR_NOT_EMPTY" in (runner or "")
            and "OUTPUT_DIR_NOT_EMPTY" in combined_test_terms_source(qa_text),
            "single-use claim and non-empty output-dir refusal are static and tested",
        )
    )

    required_qa_terms = (
        "--synthetic-qa",
        "--wall-seconds",
        "SYNTHETIC_DELAY_ENV",
        "RLIMIT_AS",
        "CLAIM_ALREADY_CONSUMED",
        "REFERENCE_MAPPING_ARTIFACT_SHA256",
        "bwrap",
        "37",
        "write_runtime_spy",
    )
    checks.append(
        _check(
            "W9-QA-TESTS-COVER-COUNTEREXAMPLES",
            all(term in combined_qa for term in required_qa_terms),
            f"terms={sorted(term for term in required_qa_terms if term not in combined_qa)}",
        )
    )
    checks.append(
        _check(
            "W9-QA-NO-REAL-CASF-OR-SCORER-CALL",
            "NativeScorerV1" not in combined_qa
            and "native_scorer" not in combined_qa
            and "/home/" not in combined_qa
            and "data/casp17" not in combined_qa
            and all(
                "tmp_path" in text or name.endswith("fixtures.py")
                for name, text in qa_text.items()
            ),
            "QA tests use tmp_path/synthetic fixtures only",
        )
    )
    checks.append(
        _check(
            "W9-QA-SPY-NO-SCORER-IMPORTS",
            "write_runtime_spy" in qa_text.get(QA_TESTS[0], "")
            and "spy_lines" in qa_text.get(QA_TESTS[4], "")
            and "CALL " in qa_text.get(QA_TESTS[0], "")
            and "IMPORT " in qa_text.get(QA_TESTS[0], ""),
            "runtime spy records imports/calls and tests assert zero calls",
        )
    )

    total = len(checks)
    passed = sum(1 for check in checks if check["ok"])
    failed = [check["id"] for check in checks if not check["ok"]]
    return {
        "contract": AUDIT_CONTRACT,
        "scope": AUDIT_SCOPE,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "evaluator_global_calls": EVALUATOR_GLOBAL_CALLS,
        "evaluator_calls_this_audit": 0,
        "limitations": [
            "Static source/AST audit only; product modules are never imported.",
            "Behavioral evidence is in the independent Wave-9 pytest logs and "
            "Wave-8 regression log; this audit records static contract presence.",
            "No real CASF data was opened; all fixtures are synthetic.",
            "The cumulative evaluator count stays 104; this audit makes no call.",
        ],
        "files": files,
        "checks": checks,
        "summary": {
            "passed": passed,
            "total": total,
            "failed_checks": failed,
            "verdict": "PASS" if not failed else "FAIL",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[2]
    )
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        report = build_report(root)
        text = json.dumps(report, indent=2, sort_keys=True)
        if args.json_out is not None:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(text + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"audit Wave 9 failed: {exc}")
        return 2
    print(text)
    return 0 if report["summary"]["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
