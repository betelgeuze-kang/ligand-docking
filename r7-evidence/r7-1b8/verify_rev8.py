#!/usr/bin/env python3
"""Static verification of the R7-1B REV8 enumeration accounting (synthetic only).

Checks, without loading any CASF input, deserialising a molecule or calling a
scorer:

* imports: the REV8 counter contract id/columns exist in the correspondence
  contract and are consumed by the runner; the selection-rules and run contract
  ids stay at their REV7 values (no decision table change);
* AST checks: ``EnumerationCounters`` enforces its invariants with typed
  ``CounterInvariantError`` raises, ``evaluate_correspondence`` counts
  graph-rejected visits and evaluates aligned RMSDs only for graph-valid
  mappings, ``summarize_samples`` separates the counters, the selection rules
  consume :meth:`EnumerationCounters.from_row`, and the runner emits the new
  columns while still accepting legacy REV7 row headers;
* synthetic probes: the 4/8, 8/32 and 2/4 accounting patterns (complete
  enumeration => exhaustive, truncated => unverified), the invariant failures,
  and a synthetic six-carbon ring enumeration (720 total, 12 graph-valid, 708
  graph-rejected);
* the pytest and ruff logs produced for this verification (the synthetic test
  run is recorded there, not re-run here);
* the ``FILE-SHA.tsv`` manifest (validated with the independent
  ``validate_r7_evidence`` verifier).
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract  # noqa: E402
from betelgeuze_engine_v2.docking import r7_selection_rules as rules  # noqa: E402
from tools.r7 import run_coordinate_correspondence as runner  # noqa: E402
from tools.r7 import validate_r7_evidence as validator  # noqa: E402

VERIFICATION_CONTRACT = "r7-1b8-verification/1.0.0"
DEFAULT_OUT_DIR = ROOT / "r7-evidence" / "r7-1b8"
MANIFEST_NAME = "FILE-SHA.tsv"
PYTEST_LOG = "pytest-rev8.log"
RUFF_LOG = "ruff-rev8.log"
EXPECTED_COUNTER_COLUMNS = (
    "enumeration_total",
    "enumeration_visited",
    "graph_valid_count",
    "graph_rejected_count",
    "rmsd_evaluated_count",
)
EXPECTED_PATTERNS = ((4, 4, 8), (8, 24, 32), (2, 2, 4))
CONTRACT_SOURCE = ROOT / "betelgeuze_engine_v2" / "docking" / "r7_correspondence_contract.py"
RULES_SOURCE = ROOT / "betelgeuze_engine_v2" / "docking" / "r7_selection_rules.py"
RUNNER_SOURCE = ROOT / "tools" / "r7" / "run_coordinate_correspondence.py"


def _case(name, description, passed, observed, expected) -> dict:
    return {
        "case": name,
        "description": description,
        "passed": bool(passed),
        "observed": observed,
        "expected": expected,
    }


def _function_node(tree: ast.Module, name: str) -> ast.FunctionDef | None:
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def _class_node(tree: ast.Module, name: str) -> ast.ClassDef | None:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    return None


def _method_node(class_node: ast.ClassDef, name: str) -> ast.FunctionDef | None:
    for node in class_node.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def _count_raises(node: ast.AST, exception_name: str) -> int:
    count = 0
    for child in ast.walk(node):
        if not isinstance(child, ast.Raise) or child.exc is None:
            continue
        exc = child.exc
        if isinstance(exc, ast.Call):
            exc = exc.func
        if isinstance(exc, ast.Name) and exc.id == exception_name:
            count += 1
    return count


def _keyword_names(call: ast.Call) -> set[str]:
    return {keyword.arg for keyword in call.keywords if keyword.arg is not None}


# ---------------------------------------------------------------------------
# Import / API cases
# ---------------------------------------------------------------------------


def _import_cases() -> list[dict]:
    cases: list[dict] = []
    counter_ok = (
        contract.COUNTER_CONTRACT == "r7-1b8-enumeration-counters/1.0.0"
        and runner.COUNTER_CONTRACT == contract.COUNTER_CONTRACT
        and tuple(contract.COUNTER_COLUMNS) == EXPECTED_COUNTER_COLUMNS
        and tuple(runner.COUNTER_COLUMNS) == EXPECTED_COUNTER_COLUMNS
    )
    cases.append(
        _case(
            "counter-contract-shared-by-contract-and-runner",
            "the REV8 counter contract id and the five counter columns are shared "
            "between r7_correspondence_contract and the runner",
            counter_ok,
            {
                "contract_counter_contract": getattr(contract, "COUNTER_CONTRACT", ""),
                "runner_counter_contract": getattr(runner, "COUNTER_CONTRACT", ""),
                "contract_columns": list(getattr(contract, "COUNTER_COLUMNS", ())),
                "runner_columns": list(getattr(runner, "COUNTER_COLUMNS", ())),
            },
            "r7-1b8-enumeration-counters/1.0.0 and the five columns",
        )
    )
    ids_ok = (
        contract.CONTRACT_ID == "r7-1b7-correspondence/1.0.0"
        and rules.CONTRACT_ID == "r7-1b7-selection-rules/1.0.0"
        and rules.CORRESPONDENCE_CONTRACT == contract.CONTRACT_ID
        and runner.RUN_CONTRACT == "r7-1b7-run/3.1.0"
    )
    cases.append(
        _case(
            "decision-and-run-contract-ids-unchanged",
            "the payload change is recorded in a separate counter contract id; the "
            "correspondence, selection-rules and run contract ids stay at REV7",
            ids_ok,
            {
                "correspondence": contract.CONTRACT_ID,
                "selection": rules.CONTRACT_ID,
                "run": runner.RUN_CONTRACT,
                "counter": contract.COUNTER_CONTRACT,
            },
            {
                "correspondence": "r7-1b7-correspondence/1.0.0",
                "selection": "r7-1b7-selection-rules/1.0.0",
                "run": "r7-1b7-run/3.1.0",
            },
        )
    )
    alias_ok = (
        isinstance(contract.CounterInvariantError, type)
        and issubclass(contract.CounterInvariantError, ValueError)
        and isinstance(getattr(contract.CorrespondenceResult, "candidates_examined", None), property)
        and isinstance(getattr(contract.CorrespondenceResult, "candidates_total", None), property)
    )
    cases.append(
        _case(
            "legacy-aliases-are-explicit-properties",
            "CounterInvariantError is a ValueError subclass and candidates_examined/"
            "candidates_total are documented properties aliasing graph_valid_count/"
            "enumeration_total (never stored fields)",
            alias_ok,
            {
                "error_is_value_error": issubclass(
                    getattr(contract, "CounterInvariantError", ValueError), ValueError
                ),
                "alias_properties": [
                    name
                    for name in ("candidates_examined", "candidates_total")
                    if isinstance(getattr(contract.CorrespondenceResult, name, None), property)
                ],
            },
            "typed error and two alias properties",
        )
    )
    return cases


# ---------------------------------------------------------------------------
# AST cases
# ---------------------------------------------------------------------------


def _ast_cases() -> list[dict]:
    cases: list[dict] = []
    contract_tree = ast.parse(CONTRACT_SOURCE.read_text(encoding="utf-8"))
    rules_tree = ast.parse(RULES_SOURCE.read_text(encoding="utf-8"))
    runner_tree = ast.parse(RUNNER_SOURCE.read_text(encoding="utf-8"))
    contract_text = CONTRACT_SOURCE.read_text(encoding="utf-8")

    counters_cls = _class_node(contract_tree, "EnumerationCounters")
    fields = (
        [node.target.id for node in counters_cls.body if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)]
        if counters_cls is not None
        else []
    )
    post_init = _method_node(counters_cls, "__post_init__") if counters_cls else None
    raises = _count_raises(post_init, "CounterInvariantError") if post_init else 0
    fields_ok = fields[:6] == [
        "enumeration_total",
        "enumeration_visited",
        "graph_valid_count",
        "graph_rejected_count",
        "rmsd_evaluated_count",
        "exhaustive",
    ]
    cases.append(
        _case(
            "enumeration-counters-declares-six-fields-and-enforces-invariants",
            "EnumerationCounters stores the six REV8 fields and its __post_init__ "
            "raises the typed CounterInvariantError at least six times (one per "
            "enforced invariant branch)",
            fields_ok and raises >= 6,
            {"fields": fields, "counter_invariant_raises": raises},
            "six fields and >= 6 typed raises",
        )
    )

    evaluate = _function_node(contract_tree, "evaluate_correspondence")
    evaluate_text = (
        ast.get_source_segment(contract_text, evaluate) if evaluate is not None else None
    ) or ""
    graph_gate = evaluate_text.find("_graph_automorphism(")
    visit_inc = evaluate_text.find("visited += 1")
    graph_valid = evaluate_text.find("graph_valid_count = len(views)")
    rejected = evaluate_text.find("graph_rejected_count = visited - graph_valid_count")
    evaluate_ok = (
        evaluate is not None
        and 0 <= visit_inc < graph_gate < graph_valid < rejected
        and "rmsd_evaluated_count=len(samples)" in evaluate_text
        and "exhaustive=bool(summary[\"exhaustive\"])" in evaluate_text
    )
    cases.append(
        _case(
            "evaluate-counts-visits-before-graph-gate-and-rmsd-only-after",
            "evaluate_correspondence increments visited before the graph gate, "
            "derives graph_rejected_count = visited - graph_valid_count, passes "
            "len(samples) as rmsd_evaluated_count and copies the validated counters",
            evaluate_ok,
            {
                "graph_gate_index": graph_gate,
                "visit_increment_index": visit_inc,
                "graph_valid_index": graph_valid,
                "rejected_index": rejected,
            },
            "visited += 1 < graph gate < graph_valid_count < graph_rejected_count",
        )
    )

    summarize = _function_node(contract_tree, "summarize_samples")
    summarize_text = (
        ast.get_source_segment(contract_text, summarize) if summarize is not None else None
    ) or ""
    summarize_ok = (
        summarize is not None
        and {"visited", "total", "graph_valid_count", "graph_rejected_count", "rmsd_evaluated_count"}
        <= {argument.arg for argument in summarize.args.kwonlyargs}
        and "EnumerationCounters(" in summarize_text
        and "exhaustive=total > 0 and visited == total" in summarize_text
        and '"graph_rejected_count": counters.graph_rejected_count' in summarize_text
    )
    cases.append(
        _case(
            "summarize-samples-separates-counters-and-derives-exhaustive-from-visits",
            "summarize_samples takes graph_valid_count/graph_rejected_count/"
            "rmsd_evaluated_count as explicit keywords, validates one "
            "EnumerationCounters unit and derives exhaustive only from "
            "visited == total",
            summarize_ok,
            {
                "keyword_only": [
                    argument.arg for argument in (summarize.args.kwonlyargs if summarize else [])
                ],
            },
            "five explicit keyword-only counters and one validated counter unit",
        )
    )

    result_status_ok = (
        "**self.counters.row_fields()" in contract_text
        and '"visited": str(self.graph_valid_count)' in contract_text
        and '"total": str(self.enumeration_total)' in contract_text
        and "return self.graph_valid_count" in contract_text
    )
    cases.append(
        _case(
            "correspondence-result-keeps-legacy-column-meaning-and-adds-counters",
            "row_status keeps visited = graph_valid_count and total = "
            "enumeration_total (REV7 meaning) and adds the validated counter "
            "fields; candidates_examined returns graph_valid_count",
            result_status_ok,
            {"legacy_columns": "visited/total", "counter_fields": "self.counters.row_fields()"},
            "legacy meaning preserved, counters added",
        )
    )

    unique_problems = _function_node(rules_tree, "unique_claim_problems") or _function_node(
        rules_tree, "_unique_claim_problems"
    )
    rules_text = RULES_SOURCE.read_text(encoding="utf-8")
    unique_text = (
        ast.get_source_segment(rules_text, unique_problems)
        if unique_problems is not None
        else ""
    ) or ""
    decide_text = ""
    for node in rules_tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "decide":
            decide_text = ast.get_source_segment(rules_text, node) or ""
    rules_ok = (
        unique_problems is not None
        and "counters.enumeration_visited" in unique_text
        and "counters.enumeration_total" in unique_text
        and "counters.graph_valid_count" in unique_text
        and "EnumerationCounters.from_row" in decide_text
        and "FLAG_UNIQUENESS_EVIDENCE_INVALID" in decide_text
    )
    cases.append(
        _case(
            "selection-rules-consume-from-row-counters-fail-closed",
            "r7_selection_rules decides UNIQUE_MAPPING completeness from the "
            "EnumerationCounters parsed from the row and maps a typed counter "
            "violation to UNIQUENESS_UNVERIFIED with the invalid-evidence flag",
            rules_ok,
            {
                "reads_enumeration_visited": "counters.enumeration_visited" in unique_text,
                "reads_enumeration_total": "counters.enumeration_total" in unique_text,
                "parses_from_row": "EnumerationCounters.from_row" in decide_text,
            },
            "counters parsed and validated in the UNIQUE_MAPPING branch",
        )
    )

    row_columns_assign = None
    for node in runner_tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "ROW_COLUMNS":
                    row_columns_assign = node
    runner_lists_counters = False
    if row_columns_assign is not None and isinstance(row_columns_assign.value, ast.Tuple):
        starred_names = [
            element.value.id
            for element in row_columns_assign.value.elts
            if isinstance(element, ast.Starred) and isinstance(element.value, ast.Name)
        ]
        runner_lists_counters = starred_names == ["_ROW_COLUMNS_REV7", "COUNTER_COLUMNS"]
    runner_text = RUNNER_SOURCE.read_text(encoding="utf-8")
    runner_ok = (
        runner_lists_counters
        and "LEGACY_ROW_COLUMNS = _ROW_COLUMNS_REV7" in runner_text
        and "LEGACY_ROW_COLUMNS" in runner_text
        and '"counter_contract": COUNTER_CONTRACT' in runner_text
        and "def load_rows_tsv" in runner_text
        and "header == LEGACY_ROW_COLUMNS" in runner_text
    )
    cases.append(
        _case(
            "runner-emits-new-columns-and-reads-legacy-headers",
            "runner.ROW_COLUMNS is (*_ROW_COLUMNS_REV7, *COUNTER_COLUMNS), "
            "load_rows_tsv accepts the legacy 35-column header, and the run "
            "record payload names the counter contract",
            runner_ok,
            {
                "row_columns_starred": runner_lists_counters,
                "legacy_header_accepted": "header == LEGACY_ROW_COLUMNS" in runner_text,
                "counter_contract_in_payload": '"counter_contract": COUNTER_CONTRACT' in runner_text,
            },
            "40-column writer with legacy-header reader",
        )
    )
    return cases


# ---------------------------------------------------------------------------
# Synthetic probes (in-memory constants only)
# ---------------------------------------------------------------------------


def _synthetic_cases() -> list[dict]:
    cases: list[dict] = []

    def _hexagon():
        return (
            ["C"] * 6,
            [(index, (index + 1) % 6) for index in range(6)],
            [
                (0.0, 0.0, 0.0),
                (1.30, 0.20, 0.10),
                (2.00, 1.35, -0.20),
                (1.20, 2.55, 0.30),
                (-0.15, 2.40, -0.10),
                (-0.70, 1.05, 0.25),
            ],
        )

    for graph_valid, rejected, total in EXPECTED_PATTERNS:
        samples = [0.1 + 0.35 * index for index in range(graph_valid)]
        try:
            summary = contract.summarize_samples(
                samples,
                visited=total,
                total=total,
                graph_valid_count=graph_valid,
                graph_rejected_count=rejected,
                rmsd_evaluated_count=len(samples),
            )
            truncated = contract.summarize_samples(
                samples,
                visited=graph_valid,
                total=total,
                graph_valid_count=graph_valid,
                graph_rejected_count=0,
                rmsd_evaluated_count=len(samples),
            )
            ok = (
                summary["exhaustive"] is True
                and summary["enumeration_visited"] == total
                and summary["graph_valid_count"] == graph_valid
                and summary["graph_rejected_count"] == rejected
                and summary["status"] == contract.UNIQUE_MAPPING
                and truncated["exhaustive"] is False
                and truncated["status"] == contract.UNIQUENESS_UNVERIFIED
            )
            observed = {
                "complete": {
                    "exhaustive": summary["exhaustive"],
                    "visited": summary["enumeration_visited"],
                    "valid": summary["graph_valid_count"],
                    "rejected": summary["graph_rejected_count"],
                    "status": summary["status"],
                },
                "truncated": {
                    "exhaustive": truncated["exhaustive"],
                    "status": truncated["status"],
                },
            }
        except Exception as exc:  # pragma: no cover - diagnostic path
            ok = False
            observed = {"error": f"{type(exc).__name__}: {exc}"}
        cases.append(
            _case(
                f"synthetic-pattern-{graph_valid}-of-{total}",
                "complete enumeration (visited == total, valid + rejected == "
                "visited) is exhaustive and unique; the truncated reading "
                "(visited == graph_valid) is unverified",
                ok,
                observed,
                {"complete_exhaustive": True, "truncated_exhaustive": False},
            )
        )

    # Invariant failure probes, one per invariant.
    probes = (
        (
            "visited-sum",
            dict(
                enumeration_total=8,
                enumeration_visited=8,
                graph_valid_count=4,
                graph_rejected_count=3,
                rmsd_evaluated_count=4,
                exhaustive=True,
            ),
        ),
        (
            "visited-above-total",
            dict(
                enumeration_total=8,
                enumeration_visited=9,
                graph_valid_count=4,
                graph_rejected_count=5,
                rmsd_evaluated_count=4,
                exhaustive=False,
            ),
        ),
        (
            "exhaustive-disagrees",
            dict(
                enumeration_total=8,
                enumeration_visited=8,
                graph_valid_count=4,
                graph_rejected_count=4,
                rmsd_evaluated_count=4,
                exhaustive=False,
            ),
        ),
        (
            "rmsd-above-graph-valid",
            dict(
                enumeration_total=8,
                enumeration_visited=8,
                graph_valid_count=2,
                graph_rejected_count=6,
                rmsd_evaluated_count=3,
                exhaustive=True,
            ),
        ),
    )
    for name, kwargs in probes:
        try:
            contract.EnumerationCounters(**kwargs)
            raised = ""
        except contract.CounterInvariantError as exc:
            raised = str(exc)
        cases.append(
            _case(
                f"invariant-{name}-raises",
                "an inconsistent counter set is rejected by the typed "
                "CounterInvariantError instead of being silently computed",
                bool(raised),
                {"raised": raised},
                "CounterInvariantError",
            )
        )

    elements, bonds, coords = _hexagon()
    try:
        result = contract.evaluate_correspondence(
            elements,
            coords,
            elements,
            list(reversed(coords)),
            pose_bonds=bonds,
            ref_bonds=bonds,
        )
        ring_ok = (
            result.enumeration_total == 720
            and result.enumeration_visited == 720
            and result.graph_valid_count == 12
            and result.graph_rejected_count == 708
            and result.rmsd_evaluated_count == 12
            and result.exhaustive is True
            and result.candidates_examined == result.graph_valid_count
            and result.candidates_total == result.enumeration_total
        )
        observed = {
            "enumeration_total": result.enumeration_total,
            "enumeration_visited": result.enumeration_visited,
            "graph_valid_count": result.graph_valid_count,
            "graph_rejected_count": result.graph_rejected_count,
            "rmsd_evaluated_count": result.rmsd_evaluated_count,
            "exhaustive": result.exhaustive,
            "candidates_examined": result.candidates_examined,
            "candidates_total": result.candidates_total,
        }
    except Exception as exc:  # pragma: no cover - diagnostic path
        ring_ok = False
        observed = {"error": f"{type(exc).__name__}: {exc}"}
    cases.append(
        _case(
            "synthetic-ring-enumeration-accounting",
            "a six-carbon ring (one WL class) enumerates 6! = 720 assignments, "
            "of which 12 preserve the graph (708 rejected) and 12 aligned RMSDs "
            "are evaluated; the legacy aliases report the graph-valid count",
            ring_ok,
            observed,
            {
                "enumeration_total": 720,
                "enumeration_visited": 720,
                "graph_valid_count": 12,
                "graph_rejected_count": 708,
                "rmsd_evaluated_count": 12,
            },
        )
    )
    return cases


# ---------------------------------------------------------------------------
# Logs and manifest
# ---------------------------------------------------------------------------


_PYTEST_COUNT = re.compile(r"(\d+) (passed|failed|error|errors|skipped|deselected)")


def _parse_pytest_log(path: Path) -> dict:
    if not path.is_file():
        return {"status": "MISSING", "passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    text = path.read_text(encoding="utf-8", errors="replace")
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    for number, label in _PYTEST_COUNT.findall(text):
        key = "errors" if label in ("error", "errors") else label
        if key in counts:
            counts[key] = int(number)
    return {"status": "OK", **counts, "log": str(path.relative_to(ROOT))}


def _parse_ruff_log(path: Path) -> dict:
    if not path.is_file():
        return {"status": "MISSING", "log": str(path.relative_to(ROOT))}
    text = path.read_text(encoding="utf-8", errors="replace")
    clean = "All checks passed!" in text and "error" not in text.lower()
    return {
        "status": "CLEAN" if clean else "ISSUES",
        "log": str(path.relative_to(ROOT)),
        "summary_line": text.strip().splitlines()[-1] if text.strip() else "",
    }


def _log_cases(out_dir: Path) -> tuple[list[dict], dict, dict]:
    pytest_info = _parse_pytest_log(out_dir / PYTEST_LOG)
    ruff_info = _parse_ruff_log(out_dir / RUFF_LOG)
    cases = [
        _case(
            "pytest-log-records-synthetic-tests-without-failures",
            "pytest-rev8.log exists, records passing synthetic REV8 tests and no "
            "failures or errors (the synthetic run is deferred to the log)",
            pytest_info["status"] == "OK"
            and pytest_info["passed"] > 0
            and pytest_info["failed"] == 0
            and pytest_info["errors"] == 0,
            pytest_info,
            {"passed": "> 0", "failed": 0, "errors": 0},
        ),
        _case(
            "ruff-log-clean",
            "ruff-rev8.log records a clean ruff check of the changed Python files",
            ruff_info["status"] == "CLEAN",
            ruff_info,
            {"status": "CLEAN"},
        ),
    ]
    return cases, pytest_info, ruff_info


def _manifest_cases(out_dir: Path, manifest: Path | None) -> tuple[list[dict], dict]:
    path = manifest if manifest is not None else out_dir / MANIFEST_NAME
    if not path.is_file():
        report = {
            "path": str(path),
            "status": "MISSING",
            "checked": 0,
            "ok_count": 0,
            "failures": [],
            "note": "manifest not generated yet",
        }
    else:
        try:
            result = validator.verify_manifest(path, root=ROOT)
            report = {
                "path": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
                "status": result["status"],
                "checked": result["checked"],
                "ok_count": result["ok_count"],
                "failures": [
                    {
                        "path": failure.get("path"),
                        "status": failure.get("status"),
                        "message": failure.get("message"),
                    }
                    for failure in result["failures"]
                ],
            }
        except validator.EvidenceValidationError as exc:
            report = {
                "path": str(path),
                "status": "INVALID",
                "checked": 0,
                "ok_count": 0,
                "failures": [{"status": "INVALID", "message": str(exc)}],
            }
    report["note"] = (
        "FILE-SHA.tsv lists the changed source files, tests, docs, logs and this "
        "verification tool; verification.json (the generated summary) is excluded "
        "from its own manifest to avoid a self-referential hash cycle."
    )
    cases = [
        _case(
            "manifest-pass",
            "FILE-SHA.tsv validates with the independent validate_r7_evidence "
            "verifier (every listed file re-hashed)",
            report.get("status") == "PASS",
            {
                "status": report.get("status"),
                "checked": report.get("checked"),
                "failures": report.get("failures"),
            },
            {"status": "PASS"},
        )
    ]
    return cases, report



LEGACY_ROWS = "r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv"
LEGACY_COLUMNS = 35


def _legacy_rows_report() -> dict:
    """Read-only verification of the stored REV7 rows (legacy 35-column schema).

    The stored rows have no REV8 counter columns, so the new invariants cannot be
    checked on them and are not invented here. Only the fields that exist are
    verified and the unverifiable fields are named explicitly.
    """
    import csv

    path = ROOT / LEGACY_ROWS
    if not path.exists():
        return {"status": "MISSING", "path": LEGACY_ROWS}
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        columns = list(reader.fieldnames or [])
        rows = list(reader)
    legacy = [
        "target", "file", "role", "status", "ligand_status", "ligand_key",
        "metric_contract", "reference_frame_status", "visited", "total",
        "exhaustive", "candidates", "pocket_status", "pocket_fraction",
        "unit_status", "mapping_sha256", "atoms", "correspondence_status",
        "graph_scope", "copy_status", "eligibility",
    ]
    missing_from_stored = [c for c in legacy if c not in columns]
    counter_columns = list(contract.COUNTER_COLUMNS)
    present_counter_columns = [c for c in counter_columns if c in columns]
    reported = {
        "path": LEGACY_ROWS,
        "columns": len(columns),
        "rows": len(rows),
        "legacy_columns_only": len(columns) == LEGACY_COLUMNS,
        "missing_counter_columns": [
            c for c in counter_columns if c not in columns
        ],
        "present_rev8_counter_columns": present_counter_columns,
        "expected_legacy_columns_present": not missing_from_stored,
        "row_field_mapping": {
            "legacy_visited_means": "graph_valid_count",
            "legacy_total_means": "enumeration_total",
            "legacy_exhaustive_means": "enumeration_visited == enumeration_total",
            "unrecoverable_from_legacy_rows": [
                "enumeration_visited",
                "graph_rejected_count",
                "rmsd_evaluated_count",
            ],
            "note": (
                "enumeration_visited and graph_rejected_count cannot be "
                "reconstructed from the stored columns; a row without counter "
                "columns is treated as legacy by the rules and is not promotable"
            ),
        },
        "limitation": (
            "REV7 rows carry no REV8 counter columns; the REV8 invariants are "
            "verified on synthetic fixtures only and apply to new runs"
        ),
        "status": "READ_ONLY_OK",
    }
    if missing_from_stored:
        reported["status"] = "UNEXPECTED_LEGACY_COLUMNS"
        return reported

    def as_int(row: dict, key: str) -> int:
        return int(row[key])

    visited_lt_total = [
        r for r in rows if as_int(r, "visited") < as_int(r, "total")
    ]
    exhaustive_true = [r for r in rows if r["exhaustive"] == "true"]
    exhaustive_true_inconsistent = [
        r for r in exhaustive_true if as_int(r, "visited") != as_int(r, "total")
    ]
    numbered_unverified = [
        r for r in rows
        if r["eligibility"] == "UNIQUENESS_UNVERIFIED"
        and r["role"] == "numbered_candidate"
    ]
    by_target: dict[str, dict[str, int]] = {}
    for r in rows:
        t = by_target.setdefault(r["target"], {})
        t[r["eligibility"]] = t.get(r["eligibility"], 0) + 1
    failed_2xb8 = [r for r in rows if r["target"] == "2xb8" and r["status"] == "FAILED"]
    failure_breakdown = {
        "FAILED_2xb8_total": len(failed_2xb8),
        "SENSITIVITY_MAPPING_AMBIGUOUS_numbered": sum(
            1 for r in failed_2xb8
            if r["eligibility"] == "SENSITIVITY_MAPPING_AMBIGUOUS"
            and r["role"] == "numbered_candidate"
        ),
        "UNIQUENESS_UNVERIFIED_numbered": sum(
            1 for r in failed_2xb8
            if r["eligibility"] == "UNIQUENESS_UNVERIFIED"
            and r["role"] == "numbered_candidate"
        ),
        "EXCLUDED_REFERENCE_ALIAS": sum(
            1 for r in failed_2xb8 if r["role"] == "ligand_alias"
        ),
        "PASS_numbered": sum(
            1 for r in rows if r["target"] == "2xb8" and r["status"] == "PASS"
        ),
    }
    reported.update(
        {
            "exhaustive_true_rows": len(exhaustive_true),
            "visited_lt_total_rows": len(visited_lt_total),
            "exhaustive_true_with_visited_lt_total": len(exhaustive_true_inconsistent),
            "numbered_uniqueness_unverified": len(numbered_unverified),
            "numbered_uniqueness_unverified_by_target": {
                t: sum(1 for r in numbered_unverified if r["target"] == t)
                for t in sorted({r["target"] for r in numbered_unverified})
            },
            "eligibility_by_target": {
                t: dict(sorted(v.items())) for t, v in sorted(by_target.items())
            },
            "failed_2xb8_breakdown": failure_breakdown,
            "checks": {
                "legacy_35_columns": len(columns) == LEGACY_COLUMNS,
                "rows_370": len(rows) == 370,
                "visited_lt_total_231": len(visited_lt_total) == 231,
                "exhaustive_true_inconsistent_231": (
                    len(exhaustive_true_inconsistent) == 231
                ),
                "numbered_unverified_28": len(numbered_unverified) == 28,
                "failed_2xb8_47_21_2": (
                    failure_breakdown["SENSITIVITY_MAPPING_AMBIGUOUS_numbered"]
                    == 47
                    and failure_breakdown["UNIQUENESS_UNVERIFIED_numbered"] == 21
                    and failure_breakdown["EXCLUDED_REFERENCE_ALIAS"] == 2
                    and failure_breakdown["FAILED_2xb8_total"] == 70
                ),
            },
        }
    )
    return reported


def _legacy_cases(legacy: dict) -> list[dict]:
    checks = legacy.get("checks") or {}
    cases = []
    for name, description in (
        ("legacy-readonly-columns", "stored REV7 rows keep the 35-column schema (no REV8 counters)"),
        ("legacy-readonly-rows", "stored REV7 rows: 370 rows, 231 visited<total with exhaustive=true, 28 numbered UNIQUENESS_UNVERIFIED"),
        ("legacy-readonly-2xb8", "stored 2xb8 FAILED decomposition 47+21+2 = 70"),
    ):
        if name.endswith("columns"):
            ok = bool(checks.get("legacy_35_columns")) and bool(checks.get("rows_370"))
        elif name.endswith("rows"):
            ok = bool(checks.get("visited_lt_total_231")) and bool(
                checks.get("exhaustive_true_inconsistent_231")
            ) and bool(checks.get("numbered_unverified_28"))
        else:
            ok = bool(checks.get("failed_2xb8_47_21_2"))
        cases.append(
            _case(
                name,
                description,
                ok,
                {
                    "checks": checks,
                    "missing_counter_columns": legacy.get("missing_counter_columns"),
                },
                {"all_checks_true": True},
            )
        )
    return cases

def build_report(out_dir: Path, manifest: Path | None = None) -> dict:
    out_dir = Path(out_dir)
    import_cases = _import_cases()
    ast_cases = _ast_cases()
    synthetic_cases = _synthetic_cases()
    log_cases, pytest_info, ruff_info = _log_cases(out_dir)
    manifest_cases, manifest_report = _manifest_cases(out_dir, manifest)
    legacy = _legacy_rows_report()
    legacy_cases = _legacy_cases(legacy)
    cases = (
        import_cases
        + ast_cases
        + synthetic_cases
        + log_cases
        + legacy_cases
        + manifest_cases
    )
    failed = sum(1 for case in cases if not case["passed"])
    report = {
        "verification_contract": VERIFICATION_CONTRACT,
        "verdict": "VERIFIED" if failed == 0 else "FAILED",
        "summary": {
            "total": len(cases),
            "passed": len(cases) - failed,
            "failed": failed,
        },
        "contracts": {
            "correspondence": contract.CONTRACT_ID,
            "correspondence_counters": contract.COUNTER_CONTRACT,
            "selection": rules.CONTRACT_ID,
            "run": runner.RUN_CONTRACT,
            "verification": VERIFICATION_CONTRACT,
        },
        "test_counts": {
            "pytest": {
                "passed": pytest_info["passed"],
                "failed": pytest_info["failed"],
                "errors": pytest_info["errors"],
                "skipped": pytest_info["skipped"],
                "log": str((out_dir / PYTEST_LOG).relative_to(ROOT)),
            },
            "ruff": ruff_info,
        },
        "manifest": manifest_report,
        "legacy_rows": legacy,
        "import_cases": import_cases,
        "ast_cases": ast_cases,
        "synthetic_cases": synthetic_cases,
        "log_cases": log_cases,
        "legacy_cases": legacy_cases,
        "manifest_cases": manifest_cases,
        "cases": cases,
        "inputs": {
            "synthetic_fixtures_only": True,
            "casf_pickles_loaded": 0,
            "molecule_deserialization": False,
            "scoring_calls": 0,
            "files_hashed": ["r7-evidence/r7-1b8/FILE-SHA.tsv"],
        },
    }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--manifest", default=None)
    args = parser.parse_args(argv)
    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir = out_dir.resolve()
    manifest = Path(args.manifest) if args.manifest else None
    if manifest is not None and not manifest.is_absolute():
        manifest = (ROOT / manifest).resolve()
    report = build_report(out_dir, manifest=manifest)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "verification.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "verdict": report["verdict"],
                "passed": report["summary"]["passed"],
                "total": report["summary"]["total"],
                "failed": report["summary"]["failed"],
                "pytest": report["test_counts"]["pytest"],
                "manifest": report["manifest"].get("status"),
                "out_dir": str(out_dir),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0 if report["verdict"] == "VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
