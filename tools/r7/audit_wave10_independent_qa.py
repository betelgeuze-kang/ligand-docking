#!/usr/bin/env python3
"""Static independent QA audit for the Wave-10 SF-1A -> SF-1B handoff.

This audit is intentionally static and read-only: it reads source, test and
documentation text, computes hashes and checks declared contract surfaces.  It
never imports product modules, never opens a CASF file and never invokes a
scorer or the native extension.  Behavioral evidence lives in the independent
Wave-10 pytest log; this report records contract presence and QA coverage.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

AUDIT_CONTRACT = "r7-wave10-independent-audit/1.0.0"
AUDIT_SCOPE = "static-contract-audit"
EVALUATOR_GLOBAL_CALLS = 104

ARTIFACT = "betelgeuze_engine_v2/docking/r7_sf1a_molecule_artifact.py"
STORE = "betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py"
CONTEXT = "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py"
PREPARED_RUN = "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py"
RUNNER = "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py"
WORKER = "betelgeuze_engine_v2/docking/r7_1gpk_preparation_worker.py"
SF1A_CLI = "tools/r7/run_sf1a_preparation.py"
SF1B_CLI = "tools/r7/run_sf1b_prepared_reentry.py"

QA_IDENTITY = "tests/unit/test_r7_independent_wave10_identity.py"
QA_CLI = "tests/unit/test_r7_independent_wave10_cli_e2e.py"
QA_WAVE9_FIXTURES = "tests/unit/test_r7_independent_wave9_fixtures.py"
QA_FIXTURES = "tests/unit/r7_wave10_independent_fixtures.py"
QA_DOC = "docs/r7/R7-INDEPENDENT-QA-WAVE10.md"

PRODUCT_FILES = (
    ARTIFACT,
    STORE,
    CONTEXT,
    PREPARED_RUN,
    RUNNER,
    WORKER,
    SF1A_CLI,
    SF1B_CLI,
)
QA_TESTS = (QA_IDENTITY, QA_CLI, QA_FIXTURES, QA_WAVE9_FIXTURES)
DOCS = (QA_DOC,)

HANDOFF_FILES = (ARTIFACT, STORE, CONTEXT, PREPARED_RUN, SF1B_CLI, SF1A_CLI)
FORBIDDEN_SCORING_IDENTIFIERS = (
    "NativeScorerV1",
    "ChemistryPoseScorerV1",
    "run_authenticated_scorer_v1_guided_search",
    "native_scorer_v1",
    "score_candidate_v1",
)
FORBIDDEN_SOURCE_READERS = (
    "r7_1gpk_casf_loader",
    "r7_1gpk_complex_provider",
    "r7_1gpk_preparation_runner",
    "MolFromPDBFile",
    "MolFromMolFile",
    "MolFromMolBlock",
    "MolFromPBBlock",
    "r7_1gpk_frozen_frame",
)
FORBIDDEN_REAL_DATA_TOKENS = (
    "CASF-2016",
    "/CASF",
    "1gpk_complex.pdb",
    "rev7-repo",
    "/data/casf",
    "r7-data",
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(root: Path, relative: str) -> str:
    path = root / relative
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def _parse(text: str) -> ast.Module:
    return ast.parse(text) if text else ast.Module(body=[], type_ignores=[])


def _function_names(tree: ast.AST) -> set[str]:
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _constant(text: str, name: str) -> Any:
    tree = _parse(text)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    try:
                        return ast.literal_eval(node.value)
                    except (ValueError, TypeError, SyntaxError):
                        return None
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
            and node.value is not None
        ):
            try:
                return ast.literal_eval(node.value)
            except (ValueError, TypeError, SyntaxError):
                return None
    return None


def _has_return_constant(text: str, value: object) -> bool:
    tree = _parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Constant):
            if node.value.value == value:
                return True
    return False


def _identifiers_and_imports(text: str) -> tuple[set[str], set[str]]:
    tree = _parse(text)
    identifiers: set[str] = set()
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            identifiers.add(node.id)
        elif isinstance(node, ast.Attribute):
            identifiers.add(node.attr)
        elif isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module)
            imports.update(alias.name for alias in node.names)
    return identifiers, imports


def _scorer_evidence(text: str) -> dict[str, Any]:
    identifiers, imports = _identifiers_and_imports(text)
    hits = sorted((identifiers | imports) & set(FORBIDDEN_SCORING_IDENTIFIERS))
    scorer_modules = sorted(name for name in imports if "scorer_v1" in name)
    return {"identifiers": hits, "scorer_imports": scorer_modules}


def _check(check_id: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"id": check_id, "ok": bool(ok), "detail": detail}


def build_report(root: Path) -> dict[str, Any]:
    files: dict[str, str] = {}
    for relative in PRODUCT_FILES + QA_TESTS + DOCS:
        path = root / relative
        files[relative] = _sha256_file(path) if path.is_file() else "MISSING"
    missing = [name for name, digest in files.items() if digest == "MISSING"]

    artifact = _read(root, ARTIFACT)
    store = _read(root, STORE)
    context = _read(root, CONTEXT)
    prepared_run = _read(root, PREPARED_RUN)
    sf1a_cli = _read(root, SF1A_CLI)
    sf1b_cli = _read(root, SF1B_CLI)
    qa_identity = _read(root, QA_IDENTITY)
    qa_cli = _read(root, QA_CLI)
    doc = _read(root, QA_DOC)

    artifact_tree = _parse(artifact)
    store_tree = _parse(store)
    context_tree = _parse(context)
    run_tree = _parse(prepared_run)
    cli_tree = _parse(sf1b_cli)
    identity_tree = _parse(qa_identity)
    cli_test_tree = _parse(qa_cli)

    artifact_functions = _function_names(artifact_tree)
    store_functions = _function_names(store_tree)
    context_functions = _function_names(context_tree)
    run_functions = _function_names(run_tree)
    cli_functions = _function_names(cli_tree)
    identity_tests = {
        name for name in _function_names(identity_tree) if name.startswith("test_")
    }
    cli_tests = {
        name for name in _function_names(cli_test_tree) if name.startswith("test_")
    }

    checks: list[dict[str, Any]] = []
    checks.append(_check("W10-FILES-PRESENT", not missing, f"missing={missing}"))

    checks.append(
        _check(
            "W10-ARTIFACT-API",
            _constant(artifact, "MOLECULE_ARTIFACT_CONTRACT")
            == "r7-sf1a-molecule-artifact/1.0.0"
            and {
                "write_ligand_artifact",
                "write_receptor_artifact",
                "read_ligand_artifact",
                "read_receptor_artifact",
                "verify_ligand_artifact",
                "verify_receptor_artifact",
            }
            <= artifact_functions,
            "molecule artifact contract + ligand/receptor write/read/verify API",
        )
    )

    checks.append(
        _check(
            "W10-ARTIFACT-TAMPER-BINDINGS",
            {
                "topology_sha256",
                "coordinates_sha256",
                "charge_sha256",
                "identity_sha256",
                "hydrogen_parent_index",
                "expected_topology_sha256",
                "expected_coordinates_sha256",
                "expected_charge_sha256",
            }
            <= _tokens(artifact),
            "artifact record binds topology/coordinate/charge/identity + H-parent",
        )
    )

    checks.append(
        _check(
            "W10-STORE-API",
            _constant(store, "SF1A_ARTIFACT_STORE_CONTRACT")
            == "r7-sf1a-artifact-store/1.0.0"
            and _constant(store, "SF1A_ARTIFACT_MANIFEST_CONTRACT")
            == "r7-sf1a-artifact-manifest/1.0.0"
            and _constant(store, "MANIFEST_FILENAME") == "artifact_manifest.json"
            and {
                "write_ligand_artifact_with_record",
                "write_receptor_artifact_with_record",
                "write_reference_artifact",
                "read_prepared_ligand_record",
                "read_receptor_record",
                "read_reference_record",
                "assess_run_completeness",
                "write_artifact_manifest",
                "verify_artifact_manifest",
                "load_sf1a_run",
            }
            <= store_functions,
            "SF-1A store writes/verifies/loads ligand/receptor/reference artifacts",
        )
    )

    checks.append(
        _check(
            "W10-STORE-COMPLETENESS-BLOCKS-PARTIAL",
            {
                "required_candidate_ids",
                "complete",
                "candidate_statuses",
                "artifact_manifest.json",
                "ARTIFACT_MANIFEST_INCOMPLETE",
                "verify_artifact_manifest",
            }
            <= _tokens(store)
            and "ARTIFACT_MANIFEST_INCOMPLETE" in store
            and "complete" in store,
            "manifest completeness is explicit and necessary for load_sf1a_run",
        )
    )

    checks.append(
        _check(
            "W10-SF1B-CONTEXT-1.1.0",
            _constant(context, "CONTEXT_CONTRACT") == "r7-sf1b-prepared-context/1.1.0"
            and {
                "build_authenticated_context",
                "candidate_proposal_identities",
                "rdkit_molecule_to_all_atom_system",
                "prepared_ligand_to_all_atom_system",
                "receptor_to_all_atom_system",
                "_verify_system_identity",
                "_verify_residue_identity",
                "dry_run_worker_serialization",
            }
            <= context_functions
            and "reference_coordinates_sha256" in context
            and "reference system atom count differs from bound reference" in context
            and "reference provenance coordinate digest mismatch" in context,
            "SF-1B context binds prepared systems, reference coordinates and residue identity",
        )
    )

    checks.append(
        _check(
            "W10-SF1B-PREPARED-RUN",
            _constant(prepared_run, "PREPARED_RUN_CONTEXT_CONTRACT")
            == "r7-sf1b-prepared-run-context/1.0.0"
            and _constant(prepared_run, "NATIVE_WORKER_REQUEST_CONTRACT")
            == "r7-sf1b-native-worker-request/1.0.0"
            and _constant(prepared_run, "NATIVE_WORKER_DRY_RUN_STATUS") == "HOLD"
            and {"build_prepared_run_context", "PreparedRunContext"}
            <= (run_functions | {"PreparedRunContext"})
            and {"build_prepared_run_context", "_native_worker_request_payload"}
            <= run_functions
            and "scorer_called" in prepared_run
            and "evaluator_calls" in prepared_run
            and "proposal_identities" in prepared_run,
            "prepared-run binds context, proposal identities, dry-run and zero scorer calls",
        )
    )

    checks.append(
        _check(
            "W10-SF1B-CLI-SURFACE",
            _constant(sf1b_cli, "REENTRY_CONTRACT") == "r7-sf1b-reentry/1.0.0"
            and {"build_reentry", "main"} <= cli_functions
            and all(
                flag in sf1b_cli
                for flag in (
                    "--run-dir",
                    "--out",
                    "--expected-target",
                    "--expected-candidates",
                )
            )
            and {
                "load_sf1a_run",
                "build_prepared_run_context",
                "PREPARED_CONTEXT_ONLY",
                "scorer_called",
                "evaluator_calls",
                "OUTPUT_EXISTS",
                "replace",
            }
            <= _tokens(sf1b_cli)
            and "os.replace" in sf1b_cli
            and _has_return_constant(sf1b_cli, 2),
            "SF-1B final CLI consumes store, rebuilds prepared context and fails closed with exit 2",
        )
    )

    checks.append(
        _check(
            "W10-SF1B-CLI-NO-SOURCE-ACCESS",
            not any(token in sf1b_cli for token in FORBIDDEN_SOURCE_READERS)
            and "--synthetic-qa" not in sf1b_cli
            and "r7_1gpk_preparation_runner" not in sf1b_cli
            and "r7_1gpk_casf_loader" not in sf1b_cli
            and "MolFromPDBFile" not in sf1b_cli,
            "SF-1B CLI imports no CASF/PDB loader and has no synthetic bypass flag",
        )
    )

    handoff_evidence = {
        relative: _scorer_evidence(_read(root, relative)) for relative in HANDOFF_FILES
    }
    no_scorer_handoff = all(
        not evidence["identifiers"] and not evidence["scorer_imports"]
        for evidence in handoff_evidence.values()
    )
    checks.append(
        _check(
            "W10-NATIVE-SCORER-ABSENT-FROM-HANDOFF",
            no_scorer_handoff,
            f"handoff scorer evidence={handoff_evidence}",
        )
    )

    checks.append(
        _check(
            "W10-SF1A-CLI-SCORER-ZERO",
            not _scorer_evidence(sf1a_cli)["identifiers"]
            and not _scorer_evidence(sf1a_cli)["scorer_imports"],
            "SF-1A preparation CLI carries no native-scorer entry point",
        )
    )

    matrix_required = [
        "test_01_",
        "test_02_",
        "test_03_",
        "test_04_",
        "test_05_",
        "test_06_",
        "test_07_",
        "test_08_",
        "test_09a_",
        "test_09b_",
        "test_10_",
    ]
    missing_cli_items = sorted(
        prefix
        for prefix in matrix_required
        if not any(name.startswith(prefix) for name in cli_tests)
    )
    checks.append(
        _check(
            "W10-QA-CLI-MATRIX-COVERAGE",
            not missing_cli_items
            and "shutil.rmtree" in qa_cli
            and "artifact_manifest.json" in qa_cli
            and "run_sf1b_prepared_reentry.py" in qa_cli
            and "r7_sf1a_artifact_store" in qa_cli
            and "load_sf1a_run" in qa_cli,
            f"final-CLI items 1-10 present, missing={missing_cli_items}",
        )
    )

    checks.append(
        _check(
            "W10-QA-SPY-NO-SCORER-CALLS",
            "scorer_v1" in qa_cli
            and "ChemistryPoseScorerV1" in qa_cli
            and "run_authenticated_scorer_v1_guided_search" in qa_cli
            and "synthetic" in qa_cli
            and "evaluator_calls" in qa_cli
            and "104" in qa_cli,
            "runtime spy targets native scorer, asserts zero calls and cumulative 104",
        )
    )

    identity_required = {
        "test_ligand_artifact_roundtrip",
        "test_receptor_artifact_roundtrip",
        "test_same_atom_count_ligand_replacement",
        "test_same_atom_count_receptor_replacement",
        "test_reference_coordinate_change",
        "test_one_bit_coordinate_tamper",
        "test_bond_order_tamper",
        "test_formal_charge_tamper",
        "test_h_parent_mapping_tamper",
    }
    missing_identity = sorted(
        term
        for term in identity_required
        if not any(term in name for name in identity_tests)
    )
    checks.append(
        _check(
            "W10-QA-IDENTITY-MATRIX-COVERAGE",
            not missing_identity
            and "build_authenticated_context" in qa_identity
            and "prepared_ligand_to_all_atom_system" in qa_identity
            and "receptor_to_all_atom_system" in qa_identity
            and "reference_coordinates_sha256" in qa_identity
            and "canonical_system_sha256" in qa_identity,
            f"identity items present, missing={missing_identity}",
        )
    )

    checks.append(
        _check(
            "W10-QA-SYNTHETIC-ONLY",
            "synthetic" in qa_identity.lower()
            and "synthetic" in qa_cli.lower()
            and not any(
                token in qa_identity or token in qa_cli
                for token in FORBIDDEN_REAL_DATA_TOKENS
            ),
            "QA tests use synthetic fixtures only and name no real CASF data path",
        )
    )

    checks.append(
        _check(
            "W10-QA-DOC-COMPLETE",
            bool(doc)
            and all(
                term in doc
                for term in (
                    "Wave 10",
                    "SF-1A",
                    "SF-1B",
                    "PASS",
                    "FAIL",
                    "Coordinate tamper",
                    "Bond order tamper",
                    "Formal charge tamper",
                    "H-parent mapping",
                    "Candidate swap",
                    "Receptor swap",
                    "Reference coordinate",
                    "Partial success",
                    "Native scorer",
                    "FILE-SHA.tsv",
                    "validate_r7_evidence.py",
                )
            ),
            "Wave-10 QA doc records matrix verdicts, evidence manifest and validation command",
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
            "Behavioral matrix evidence is in the independent Wave-10 pytest log; "
            "this audit records contract presence and QA coverage.",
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


def _tokens(text: str) -> set[str]:
    identifiers, _ = _identifiers_and_imports(text)
    return identifiers | set(_string_literals(text))


def _string_literals(text: str) -> list[str]:
    tree = _parse(text)
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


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
        print(f"audit Wave 10 failed: {exc}")
        return 2
    print(text)
    return 0 if report["summary"]["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
