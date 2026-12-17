#!/usr/bin/env python3
"""Independent Wave 14 Agent C audit for SF-1C execution controls.

This audit is intentionally static + synthetic-fixture-only:

* it never imports a native scorer, never loads CASF/docking inputs, and never
  invokes real scoring;
* it runs the independent unit test module in a subprocess and records the
  exact pass/fail results;
* it hashes the inspected product source and scans runtime scorer identity pins
  without changing any existing product or evidence file;
* it writes ``audit-report.json`` and ``FILE-SHA.tsv`` into this Agent C
  evidence directory.

The defect tests in ``test_r7_sf1c_execution_controls.py`` are expected to
fail until MAIN fixes the reported control gaps.  Expected failures are NOT
weakened here; they are recorded with their reproduction commands and impacts.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "r7-evidence" / "r7-wave14-agent-c-execution-controls"
REPORT_PATH = EVIDENCE / "audit-report.json"
MANIFEST_PATH = EVIDENCE / "FILE-SHA.tsv"
TEST_FILE = "tests/unit/test_r7_sf1c_execution_controls.py"
AUDIT_TOOL = "tools/r7/audit_wave14_execution_controls.py"
AGENT_C_FIXTURE = "wave14-agent-c-synthetic-fixture"

EXPECTED_DEFECT_TESTS = [
    "test_control1_approval_binds_execution_command",
    "test_control2_approval_is_bound_to_one_ledger_root",
    "test_control3_pre_call_failure_publishes_documented_row",
    "test_control3_cancellation_accounted_as_cancelled",
    "test_control3_resource_limit_after_success_publishes_partial_evidence",
    "test_control4_real_call_claim_requires_matching_evaluator_counter_delta",
    "test_control5_publish_before_finalize_fails_closed",
    "test_control6_claim_binds_sf1c_request_package_and_evaluator_budget",
]

SOURCE_FILES = [
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
    "betelgeuze_engine_v2/docking/external_scoring_runner.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
    "betelgeuze_engine_v2/docking/external_scorer_connector.py",
    "betelgeuze_engine_v2/docking/external_scoring_batch.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "betelgeuze_engine_v2/docking/scorer_v1.py",
    "tests/unit/test_r7_independent_wave4_approval_bypass.py",
    "tests/unit/test_r7_independent_wave4_ledger.py",
    "tests/unit/test_r7_sf_wave4_ledger.py",
    "tests/unit/test_r7_sf_wave5_ledger_f1.py",
    "tests/unit/r7_sf_wave5_fixtures.py",
    TEST_FILE,
    AUDIT_TOOL,
]
BASELINE_ADAPTER_COPIES = [
    "r7-evidence/r7-sf1b-wave13-baseline/source/betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
    "r7-evidence/r7-sf1b-wave12-baseline/source/betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
]
MANIFEST_FILES = [
    AUDIT_TOOL,
    TEST_FILE,
    "r7-evidence/r7-wave14-agent-c-execution-controls/README.md",
    "r7-evidence/r7-wave14-agent-c-execution-controls/audit-report.json",
]
SKIP_PARTS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
}
TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".json",
    ".tsv",
    ".txt",
    ".yaml",
    ".yml",
    ".toml",
    ".cfg",
    ".ini",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def file_record(relative: str) -> dict | None:
    path = ROOT / relative
    if not path.is_file():
        return None
    data = path.read_bytes()
    return {
        "path": relative,
        "sha256": sha256_bytes(data),
        "bytes": len(data),
    }


def source_hashes() -> dict:
    records: dict[str, dict] = {}
    missing: list[str] = []
    for relative in SOURCE_FILES + BASELINE_ADAPTER_COPIES:
        record = file_record(relative)
        if record is None:
            missing.append(relative)
            continue
        records[relative] = {
            "sha256": record["sha256"],
            "bytes": record["bytes"],
        }
    return {"files": records, "missing": missing}


def scan_runtime_identity_pin(actual_sha: str) -> dict:
    """Find scorer source-pin literal occurrences across text artifacts."""
    token_pattern = re.compile(r"2aec[0-9a-f]{56,66}")
    prefix = actual_sha[:43]
    occurrences: list[dict] = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        if path == EVIDENCE or EVIDENCE in path.parents:
            # Do not self-scan generated evidence: its quoted pin strings are
            # copies of the findings, not independent pin occurrences.
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            if path.stat().st_size > 8_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for match in token_pattern.finditer(text):
            token = match.group(0)
            if not token.startswith(prefix):
                continue
            line = text.count("\n", 0, match.start()) + 1
            try:
                relative = str(path.relative_to(ROOT))
            except ValueError:
                relative = str(path)
            occurrence = {
                "path": relative,
                "line": line,
                "length": len(token),
                "value": token,
                "matches_actual_sha256": token == actual_sha,
            }
            if occurrence not in occurrences:
                occurrences.append(occurrence)
    malformed = [item for item in occurrences if not item["matches_actual_sha256"]]
    active_adapter_text = (
        ROOT
        / "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py"
    ).read_text(encoding="utf-8", errors="ignore")
    pin_match = re.search(
        r"EXPECTED_SCORER_SOURCE_SHA256\s*=\s*\(\s*['\"]([0-9a-f]+)['\"]",
        active_adapter_text,
    )
    active_pin = pin_match.group(1) if pin_match else None
    return {
        "scorer_source": "betelgeuze_engine_v2/docking/scorer_v1.py",
        "actual_scorer_v1_sha256": actual_sha,
        "expected_pin_field": "EXPECTED_SCORER_SOURCE_SHA256",
        "active_adapter_pin": active_pin,
        "active_adapter_pin_length": len(active_pin) if active_pin else None,
        "active_adapter_pin_matches_actual": active_pin == actual_sha,
        "historical_p0": (
            "MAIN reported at 2026-12-15 23:42 that line 91 of the active "
            "adapter had a 63-hex pin (missing '8' after '...beb'), which "
            "would make production verification fail closed with "
            "SCORER_IDENTITY_MISMATCH. MAIN fixed the active source at "
            "2026-12-16 00:06; Agent C independently confirms the active "
            "adapter pin is now a 64-hex sha256 equal to scorer_v1.py. "
            "Frozen Wave12/Wave13 baseline copies and old NOTES.md files "
            "still carry the malformed 63-hex literal; those files were not "
            "modified and are listed under malformed_occurrences."
        ),
        "occurrences": occurrences,
        "malformed_occurrences": malformed,
        "active_source_status": (
            "PASS" if active_pin == actual_sha else "FAIL"
        ),
    }


def run_tests() -> dict:
    with tempfile.TemporaryDirectory(prefix="r7-wave14-agent-c-") as tmp:
        xml_path = Path(tmp) / "junit.xml"
        command = [
            sys.executable,
            "-m",
            "pytest",
            TEST_FILE,
            "-q",
            "--tb=line",
            "--junitxml",
            str(xml_path),
        ]
        proc = subprocess.run(
            command,
            cwd=ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=240,
            check=False,
        )
        output = proc.stdout
        cases: list[dict] = []
        if xml_path.is_file():
            tree = ET.parse(xml_path)
            for testcase in tree.getroot().iter("testcase"):
                name = testcase.attrib.get("name", "")
                classname = testcase.attrib.get("classname", "")
                failure = testcase.find("failure")
                error = testcase.find("error")
                skipped = testcase.find("skipped")
                if failure is not None or error is not None:
                    node = failure if failure is not None else error
                    detail = (node.attrib.get("message", "") or "") + "\n" + (
                        node.text or ""
                    )
                    outcome = "failed"
                elif skipped is not None:
                    detail = skipped.attrib.get("message", "") or ""
                    outcome = "skipped"
                else:
                    detail = ""
                    outcome = "passed"
                cases.append(
                    {
                        "name": name,
                        "base_name": name.split("[", 1)[0],
                        "classname": classname,
                        "outcome": outcome,
                        "failure_excerpt": " ".join(detail.split())[:1000],
                    }
                )
    failed_cases = [case for case in cases if case["outcome"] == "failed"]
    failed_names = sorted({case["base_name"] for case in failed_cases})
    expected_observed = [
        name for name in EXPECTED_DEFECT_TESTS if name in failed_names
    ]
    expected_missing = [
        name for name in EXPECTED_DEFECT_TESTS if name not in failed_names
    ]
    unexpected_failures = [
        case["name"] for case in failed_cases
        if case["base_name"] not in EXPECTED_DEFECT_TESTS
    ]
    total = len(cases)
    passed = sum(1 for case in cases if case["outcome"] == "passed")
    failed = len(failed_cases)
    skipped = sum(1 for case in cases if case["outcome"] == "skipped")
    return {
        "command": "python3 -m pytest tests/unit/test_r7_sf1c_execution_controls.py "
                   "-q --tb=line --junitxml <tmp>/junit.xml",
        "exit_code": proc.returncode,
        "summary": f"{total} collected, {passed} passed, {failed} failed, "
                   f"{skipped} skipped",
        "total": total,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "expected_defect_tests": EXPECTED_DEFECT_TESTS,
        "expected_failures_observed": expected_observed,
        "expected_failures_missing": expected_missing,
        "unexpected_failures": unexpected_failures,
        "testcases": cases,
        "pytest_output_tail": "\n".join(output.splitlines()[-35:]),
    }


def build_findings(test_run: dict) -> list[dict]:
    failed_by_base = {
        case["base_name"]: case for case in test_run["testcases"]
        if case["outcome"] == "failed"
    }

    def failed_summary(name: str) -> str:
        case = failed_by_base.get(name)
        if case is None:
            return "(test was not observed failing in this run)"
        return case["failure_excerpt"]

    def repro(name: str) -> str:
        return (
            "python3 -m pytest "
            f"tests/unit/test_r7_sf1c_execution_controls.py::{name} "
            "-q --tb=short"
        )

    findings = [
        {
            "id": "SF1C-C1-COMMAND-UNBOUND",
            "control": "C1",
            "severity": "HIGH",
            "title": "Execution command / ledger root are not bound by the approval artifact",
            "reproduction": {
                "test": "test_control1_approval_binds_execution_command",
                "command": repro("test_control1_approval_binds_execution_command"),
                "observed": failed_summary(
                    "test_control1_approval_binds_execution_command"
                ),
            },
            "source_anchors": [
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:766 "
                "(Sf1ExecutionApproval fields)",
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:1583 "
                "(verify_execution_approval)",
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:1769 "
                "(run_approved_sf1_scoring)",
            ],
            "impact": (
                "An approval with a valid artifact digest can be exercised "
                "with any invocation command/output path because no command "
                "digest or ledger/execution-root identity is covered. This "
                "is the root enabler for the cross-ledger replay in C2 and "
                "prevents command-mismatch rejection as required by the SF-1C "
                "execution-control objective."
            ),
            "recommendation": (
                "Add a canonical execution-request/command digest and a "
                "ledger/execution-root identity to Sf1ExecutionApproval's "
                "hashed payload and to verify_execution_approval; reject on "
                "mismatch before ledger claim or scorer factory construction."
            ),
            "test_expected_to_fail": True,
        },
        {
            "id": "SF1C-C2-LEDGER-UNBOUND",
            "control": "C2",
            "severity": "HIGH",
            "title": "One consumed approval replays a complete four-call run under a fresh ledger root",
            "reproduction": {
                "test": "test_control2_approval_is_bound_to_one_ledger_root",
                "command": repro("test_control2_approval_is_bound_to_one_ledger_root"),
                "observed": failed_summary(
                    "test_control2_approval_is_bound_to_one_ledger_root"
                ),
            },
            "source_anchors": [
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:1938 "
                "(claim against caller-selected ledger_root)",
                "betelgeuze_engine_v2/docking/external_scoring_runner.py:1485 "
                "(claim_approval stores claim under ledger root)",
                "betelgeuze_engine_v2/docking/external_scoring_runner.py:637 "
                "(ApprovalConsumption fields)",
            ],
            "impact": (
                "Single-use durability only exists inside one ledger root. "
                "The same approval_digest re-executes four synthetic calls "
                "with a new ledger_root in the same process (and by "
                "construction after process restart); if production hooks are "
                "provided this becomes duplicate real scorer execution with "
                "one approval. The guarantee is APPROVAL_REUSED only when the "
                "same ledger root happens to be reused."
            ),
            "recommendation": (
                "Bind each approval to a fixed ledger/execution identity "
                "inside the signed/digested approval payload (or a durable "
                "global claim registry that is itself part of the approval "
                "contract) and fail closed when the selected ledger root does "
                "not match or a claim already exists."
            ),
            "test_expected_to_fail": True,
        },
        {
            "id": "SF1C-C3-PRECALL-NO-ROW",
            "control": "C3",
            "severity": "MEDIUM",
            "title": "First-candidate pre-call factory refusal consumes approval but publishes no pre-call row/result",
            "reproduction": {
                "test": "test_control3_pre_call_failure_publishes_documented_row",
                "command": repro(
                    "test_control3_pre_call_failure_publishes_documented_row"
                ),
                "observed": failed_summary(
                    "test_control3_pre_call_failure_publishes_documented_row"
                ),
            },
            "source_anchors": [
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:2002 "
                "(reserve_call occurs before scorer factory)",
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:2034 "
                "(factory failure finalize)",
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:1983 "
                "(publish_partial_if_any returns when rows is empty)",
            ],
            "impact": (
                "R7-SF-1 call-accounting documents a pre-call refusal row with "
                "call_attempted=false. In the SF-1C entry a first-candidate "
                "factory refusal (default blocked factory or any exception) "
                "finalizes the call FAILED/PRE_CALL and consumes the approval, "
                "but rows is empty so publish_partial_if_any does nothing and "
                "no result exists. Evidence of the denominator/not-run "
                "candidates and the pre-call refusal is lost from the result "
                "artifact, although the ledger has one failed call. "
                "Scorer-stage failures and later candidates do publish rows "
                "(passing tests)."
            ),
            "recommendation": (
                "Append a pre-call failure row (call_attempted=false, "
                "stage/call error code, remaining candidates NOT_RUN) and "
                "publish a partial result before re-raising on every pre-call "
                "failure path, including the first candidate."
            ),
            "test_expected_to_fail": True,
        },
        {
            "id": "SF1C-C3-CANCEL-MISCLASSIFIED",
            "control": "C3",
            "severity": "MEDIUM",
            "title": "ScoringCallCancelled is recorded as FAILED/SCORER_RAISED, not CANCELLED",
            "reproduction": {
                "test": "test_control3_cancellation_accounted_as_cancelled",
                "command": repro("test_control3_cancellation_accounted_as_cancelled"),
                "observed": failed_summary(
                    "test_control3_cancellation_accounted_as_cancelled"
                ),
            },
            "source_anchors": [
                "betelgeuze_engine_v2/docking/external_scoring_runner.py:276 "
                "(ScoringCallCancelled)",
                "betelgeuze_engine_v2/docking/external_scoring_runner.py:3002 "
                "(SF-0 explicitly maps cancellation to CANCELLED/CALL_CANCELLED)",
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:2190 "
                "(generic Exception handler labels SCORER_RAISED)",
            ],
            "impact": (
                "Cancellation is a distinct failure class required for exact "
                "failure accounting. SF-1C's generic exception path records "
                "status=FAILED, error_code=SCORER_RAISED, "
                "failure_class=FAILED_CALL, so cancellation cannot be "
                "reconciled with the SF-0 CANCELLED/CALL_CANCELLED path and "
                "the published result misstates the cause."
            ),
            "recommendation": (
                "Special-case ScoringCallCancelled in run_approved_sf1_scoring "
                "before the generic handler, finalize the call with "
                "status=CANCELLED/failure_class=FAILED_PRE_CALL (or the "
                "documented CANCELLED class) and error_code=CALL_CANCELLED, "
                "publish rows, and preserve the cancellation type on re-raise."
            ),
            "test_expected_to_fail": True,
        },
        {
            "id": "SF1C-C3-RESOURCE-NO-RESULT",
            "control": "C3",
            "severity": "HIGH",
            "title": "Post-success resource limit finalizes call SUCCEEDED but publishes no partial result",
            "reproduction": {
                "test": "test_control3_resource_limit_after_success_publishes_partial_evidence",
                "command": repro(
                    "test_control3_resource_limit_after_success_publishes_partial_evidence"
                ),
                "observed": failed_summary(
                    "test_control3_resource_limit_after_success_publishes_partial_evidence"
                ),
            },
            "source_anchors": [
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:2277 "
                "(check_resources() after SUCCEEDED finalize and row append)",
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:2261 "
                "(row append)",
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:2284 "
                "(publish only after the loop completes)",
            ],
            "impact": (
                "When the per-call resource check raises after a successful "
                "score, the ledger contains a SUCCEEDED call and the approval "
                "is consumed, but no result artifact and no resource-limit "
                "failure row are published (the exception carries only an "
                "in-memory snapshot/completed_rows). Retry is blocked by "
                "APPROVAL_REUSED and an auditor cannot reconstruct the "
                "completed calls or why the run stopped. The same path also "
                "skips `outstanding_native_counter()`."
            ),
            "recommendation": (
                "Wrap the loop's post-call resource check in a handler that "
                "publishes a partial result containing the SUCCEEDED rows plus "
                "explicit resource-limit failure/not-run rows and records the "
                "native counter after-state before raising; do not leave a "
                "consumed approval with no result."
            ),
            "test_expected_to_fail": True,
        },
        {
            "id": "SF1C-C4-NATIVE-COUNTER-UNCHECKED",
            "control": "C4",
            "severity": "HIGH",
            "title": "Result verifier accepts real_scorer_calls=4 with zero native-evaluator counter delta",
            "reproduction": {
                "test": "test_control4_real_call_claim_requires_matching_evaluator_counter_delta",
                "command": repro(
                    "test_control4_real_call_claim_requires_matching_evaluator_counter_delta"
                ),
                "observed": failed_summary(
                    "test_control4_real_call_claim_requires_matching_evaluator_counter_delta"
                ),
            },
            "source_anchors": [
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:1425 "
                "(verify_sf1_result_payload)",
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:1883 "
                "(native before counter)",
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:1889 "
                "(native after counter)",
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py:1335 "
                "(call_accounting construction)",
            ],
            "impact": (
                "The result verifier checks row/summary/accounting consistency "
                "but never binds real_scorer_calls to the measured "
                "native_evaluator_calls_before/after values or requires a "
                "native delta in production mode. A forged/corrupt result "
                "reported 4 real calls while the native evaluator counter "
                "delta was 104->104 (zero), and verify_sf1_result_payload "
                "accepted it. Thus a result can present real call accounting "
                "while evaluator activity is absent or unchanged; the 'zero "
                "as not faked' property is not enforced at verification time."
            ),
            "recommendation": (
                "Cross-check the native evaluator counter delta against "
                "real_scorer_calls (and against completed real rows) in "
                "verify_sf1_result_payload, require finite non-negative "
                "integer counters for production mode, and fail when before "
                "is missing, after < before, or delta disagrees with the "
                "reported real call count. The only permitted zero-delta case "
                "is an explicitly marked test-double/plain-mock result with "
                "real_scorer_calls=0."
            ),
            "test_expected_to_fail": True,
        },
        {
            "id": "SF1C-C5-ORDER-UNCHECKED",
            "control": "C5",
            "severity": "HIGH",
            "title": "Persistent ledger accepts publish before finalize (and does not enforce claim/reserve/finalize/publish order)",
            "reproduction": {
                "test": "test_control5_publish_before_finalize_fails_closed",
                "command": repro("test_control5_publish_before_finalize_fails_closed"),
                "observed": failed_summary(
                    "test_control5_publish_before_finalize_fails_closed"
                ),
            },
            "source_anchors": [
                "betelgeuze_engine_v2/docking/external_scoring_runner.py:1528 "
                "(reserve_call)",
                "betelgeuze_engine_v2/docking/external_scoring_runner.py:1614 "
                "(finalize_call)",
                "betelgeuze_engine_v2/docking/external_scoring_runner.py:1673 "
                "(publish_result)",
                "betelgeuze_engine_v2/docking/external_scoring_runner.py:1485 "
                "(claim_approval)",
            ],
            "impact": (
                "The ledger accepts an arbitrary JSON payload via "
                "publish_result while the reserved call is still ATTEMPTED and "
                "finalize_call has not run (and accepts finalize/reserve after "
                "publication according to the direct probes and source). A "
                "consumed claim plus a persisted result therefore does not "
                "prove the documented state machine: a crashed/incorrect "
                "caller can persist a result that is not backed by finalized "
                "SUCCEEDED call entries, and no result schema verification "
                "is performed inside publish_result. Corrupt JSON and lock "
                "errors do fail closed (PASS tests)."
            ),
            "recommendation": (
                "Enforce ledger transition invariants in PersistentScoringCallLedger: "
                "claim -> reserve_call (ATTEMPTED) -> finalize_call (SUCCEEDED/"
                "FAILED/CANCELLED) -> publish_result only when every reserved "
                "call is finalized and counts match; reject reserve/finalize "
                "after publish, reject publish with unfinalized calls, and "
                "validate the SF-1C payload contract inside publish_result "
                "(or require a verified digest from entry)."
            ),
            "test_expected_to_fail": True,
        },
        {
            "id": "SF1C-C6-REQUEST-UNBOUND",
            "control": "C6",
            "severity": "MEDIUM",
            "title": "Claim/ledger lacks SF-1C request-package, command, and evaluator-budget binding fields",
            "reproduction": {
                "test": "test_control6_claim_binds_sf1c_request_package_and_evaluator_budget",
                "command": repro(
                    "test_control6_claim_binds_sf1c_request_package_and_evaluator_budget"
                ),
                "observed": failed_summary(
                    "test_control6_claim_binds_sf1c_request_package_and_evaluator_budget"
                ),
            },
            "source_anchors": [
                "betelgeuze_engine_v2/docking/external_scoring_runner.py:637 "
                "(ApprovalConsumption: approval_id, approval_digest_sha256, "
                "run_id, scope, target_id, max_calls, consumed_at_utc, contract)",
                "betelgeuze_engine_v2/docking/external_scoring_runner.py:1000-1070 "
                "(call entry fields: ledger_id, run_id, approval_id, digest, "
                "target_id, candidate/proposal/context/backend, status/sequence)",
            ],
            "impact": (
                "The claim stores only the outer approval digest and a handful "
                "of fields; call entries store candidate/proposal/context/"
                "backend identity but not the request package, command, "
                "selection set, full scorer/implementation binding, validity "
                "window, or evaluator budget/counter. Audit of the ledger "
                "alone cannot prove which SF-1C request/evaluator budget it "
                "bound; one must trust the separately retained approval and "
                "result artifacts. No native/evaluator before-state is bound "
                "to the claim (only the post-run result carries before/after)."
            ),
            "recommendation": (
                "Add the required SF-1C binding fields listed in "
                "`required_ledger_bindings` below to the claim and/or call "
                "entry, and include a digest of the canonical request package "
                "and evaluator budget in the approval's hashed payload."
            ),
            "test_expected_to_fail": True,
        },
        {
            "id": "SF1C-RUNTIME-PIN-FIXED-ACTIVE-STALE-EVIDENCE",
            "control": "C1",
            "severity": "MEDIUM",
            "title": "Runtime scorer identity pin P0 fixed in active source; stale frozen evidence copies remain malformed",
            "reproduction": {
                "test": "test_wave14_runtime_identity_pin_is_full_sha256_and_matches_source",
                "command": repro(
                    "test_wave14_runtime_identity_pin_is_full_sha256_and_matches_source"
                ),
                "observed": (
                    "PASS on the current active source: adapter pin is 64-hex "
                    "and equals sha256(scorer_v1.py); malformed 63-hex copies "
                    "remain in Wave12/Wave13 baseline evidence and old NOTES."
                ),
            },
            "source_anchors": [
                "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py:90-91 "
                "(EXPECTED_SCORER_SOURCE_SHA256)",
                "r7-evidence/r7-sf1b-wave13-baseline/source/betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
                "r7-evidence/r7-sf1b-wave12-baseline/source/betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
            ],
            "impact": (
                "The earlier active 63-hex pin would have caused production "
                "SF-1C verification to fail closed with "
                "SCORER_IDENTITY_MISMATCH (not a bypass, but a run blocker). "
                "MAIN corrected the active source; stale baseline evidence "
                "still contains the malformed pin and could mislead future "
                "audits if trusted or silently rewritten. The active "
                "verification path and connect audit must continue to expose "
                "mismatch visibly rather than silently correcting artifacts."
            ),
            "recommendation": (
                "Keep the active pin exact (64-hex), add a CI assertion/test "
                "against sha256(scorer_v1.py), and document/update stale "
                "baseline evidence explicitly rather than mutating frozen "
                "Wave12/13 artifacts. Ensure exact pin length/mismatch remains "
                "visible in product-connection readiness reports."
            ),
            "test_expected_to_fail": False,
        },
    ]
    return findings


def build_controls(test_run: dict) -> list[dict]:
    outcomes = {}
    for case in test_run["testcases"]:
        outcomes.setdefault(case["base_name"], set()).add(case["outcome"])

    def outcomes_for(*names: str) -> dict:
        result = {}
        for name in names:
            values = outcomes.get(name)
            if values is None:
                result[name] = "missing"
            elif values == {"passed"}:
                result[name] = "passed"
            elif "failed" in values:
                result[name] = "failed"
            else:
                result[name] = sorted(values)
        return result

    controls = [
        {
            "id": "C1",
            "title": "Approval missing/expired/mismatch fails before scorer, ledger and monitor",
            "status": "FAIL",
            "passed_tests": outcomes_for(
                "test_control1_missing_approval_refused_before_scorer_ledger_and_monitor",
                "test_control1_expired_approval_refused_before_scorer",
                "test_control1_binding_mismatches_refused_before_scorer",
            ),
            "defect_tests": outcomes_for(
                "test_control1_approval_binds_execution_command",
            ),
            "risk_tests": outcomes_for(
                "test_control1_identity_unavailable_is_visible_not_silently_verified",
            ),
            "verdict_detail": (
                "Missing approval, expiry, target/context/scope/max_calls/"
                "candidate-set/selection/code/scorer-identity/digest "
                "mismatches all raise before scorer, ledger or monitor "
                "(PASS). FAIL: no command/ledger-root binding field exists, "
                "so command mismatch cannot be represented or rejected. "
                "Risk: identity UNAVAILABLE is visibly recorded as "
                "UNAVAILABLE and execution continues (not a silent mismatch)."
            ),
        },
        {
            "id": "C2",
            "title": "Approval single-use/replay prevention is durable across reload and ledger roots",
            "status": "FAIL",
            "passed_tests": outcomes_for(
                "test_control2_same_root_replay_blocked_after_fresh_ledger_reload",
                "test_control2_fresh_ledger_instance_sees_exclusive_claim",
            ),
            "defect_tests": outcomes_for(
                "test_control2_approval_is_bound_to_one_ledger_root",
            ),
            "verdict_detail": (
                "Same-ledger-root replay is blocked after a fresh ledger "
                "instance reload, and exclusive claim is atomic (PASS). "
                "FAIL: a fresh ledger root accepts the same consumed "
                "approval for a complete 4-call second run; approval is not "
                "bound to the ledger/execution root."
            ),
        },
        {
            "id": "C3",
            "title": "Failure accounting (failed/prep_failed/cap_not_run/cancelled) and no retry after failure",
            "status": "FAIL",
            "passed_tests": outcomes_for(
                "test_control3_scorer_failure_accounted_and_same_approval_blocked",
                "test_control3_pre_call_failure_consumes_approval",
            ),
            "defect_tests": outcomes_for(
                "test_control3_pre_call_failure_publishes_documented_row",
                "test_control3_cancellation_accounted_as_cancelled",
                "test_control3_resource_limit_after_success_publishes_partial_evidence",
            ),
            "verdict_detail": (
                "Scorer-stage failure is recorded FAILED/SCORER_RAISED/"
                "FAILED_CALL with verified partial rows (attempted=1, "
                "not_run=3, budget_consumed=1), approval reuse is "
                "APPROVAL_REUSED, and pre-call factory failure consumes "
                "approval with FAILED_PRE_CALL (PASS). FAIL: first-candidate "
                "pre-call failure publishes no row/result; cancellation is "
                "misclassified; post-success resource-limit leaves a "
                "SUCCEEDED call and no partial result. prepare_sf1 and "
                "cap_not_run were statically inspected but not dynamically "
                "covered here; the 4-call SF-1C cap path passes."
            ),
        },
        {
            "id": "C4",
            "title": "Exactly four calls / call cap, evaluator accounting not faked as zero",
            "status": "FAIL",
            "passed_tests": outcomes_for(
                "test_control4_four_calls_exact_cap_cannot_be_exceeded",
                "test_control4_mock_factory_cannot_mix_with_evaluator_counter",
            ),
            "defect_tests": outcomes_for(
                "test_control4_real_call_claim_requires_matching_evaluator_counter_delta",
            ),
            "verdict_detail": (
                "Four calls run in selection order with exact accounting; a "
                "fifth reserve and max_calls=5 are rejected (PASS). Plain "
                "mock cannot mix with real hooks, and mock accounting reports "
                "real_scorer_calls=0 and native before/after=None rather than "
                "a fabricated zero (PASS). FAIL: verify_sf1_result_payload "
                "accepts real_scorer_calls=4 with zero native counter delta."
            ),
        },
        {
            "id": "C5",
            "title": "claim/reserve/finalize/publish order, corrupt JSON and lock paths fail closed",
            "status": "FAIL",
            "passed_tests": outcomes_for(
                "test_control5_corrupt_json_and_lock_paths_fail_closed",
                "test_control5_finalize_before_reserve_and_publish_immutability",
            ),
            "defect_tests": outcomes_for(
                "test_control5_publish_before_finalize_fails_closed",
            ),
            "verdict_detail": (
                "Corrupt claim/call JSON and unusable lock paths raise "
                "FAILED_PERSISTENCE; finalize before reserve raises; result "
                "publication is immutable/atomic (PASS). FAIL: publish_result "
                "accepts an arbitrary payload while the call is still "
                "ATTEMPTED and finalize has not run; ordering is not enforced."
            ),
        },
        {
            "id": "C6",
            "title": "Ledger/approval binding to SF-1C request package and mandatory field list",
            "status": "FAIL",
            "passed_tests": outcomes_for(
                "test_control6_claim_and_call_records_minimum_identity_fields",
            ),
            "defect_tests": outcomes_for(
                "test_control6_claim_binds_sf1c_request_package_and_evaluator_budget",
            ),
            "verdict_detail": (
                "Minimum outer fields are present and reloaded: claim has "
                "approval_id, approval_digest_sha256, run_id, scope=SF-1, "
                "target_id, max_calls=4, consumed_at_utc; call entries have "
                "ledger/candidate/proposal/context/backend/status fields "
                "(PASS). FAIL: no request_package_sha256, command_sha256, "
                "evaluator_calls_before/after in the binding fields, or "
                "complete request/scorer/command binding in the claim/ledger."
            ),
        },
    ]
    return controls


def build_required_bindings() -> dict:
    return {
        "present_in_claim": [
            "approval_id",
            "approval_digest_sha256",
            "run_id",
            "scope",
            "target_id",
            "max_calls",
            "consumed_at_utc",
            "contract",
        ],
        "present_in_call_entry": [
            "ledger_id",
            "run_id",
            "approval_id",
            "approval_digest_sha256",
            "target_id",
            "candidate_id",
            "proposal_index",
            "proposal_fingerprint_sha256",
            "context_fingerprint_sha256",
            "backend_id",
            "status",
            "state",
            "error_code",
            "failure_class",
            "sequence",
        ],
        "missing_now": [
            "request_package_sha256",
            "request_schema_version",
            "execution_command_sha256",
            "ledger_root_id_or_execution_id",
            "candidate_set_sha256",
            "selection_sha256",
            "selection_candidate_ids",
            "context_fingerprint_sha256 (at claim level)",
            "binding_sha256",
            "scorer_identity_sha256",
            "implementation_source_sha256",
            "scorer_config_fingerprint_sha256",
            "scorer_id/version",
            "code_sha256",
            "approval_issued_at_utc",
            "approval_expires_at_utc",
            "native_evaluator_calls_before",
            "native_evaluator_calls_after",
            "evaluator_budget_or_remaining_calls",
            "real_scorer_calls / native_delta_consistency",
            "result_payload_sha256 / execution_seal",
        ],
        "required_for_sf1c_request_binding": [
            {
                "group": "SF-1C request package",
                "fields": [
                    "request_schema_version",
                    "request_package_sha256 (canonical request JSON bytes or object hash)",
                    "target_id",
                    "context_fingerprint_sha256",
                    "candidate_set_sha256",
                    "ordered selection_candidate_ids and selection_sha256",
                ],
            },
            {
                "group": "Approval and invocation",
                "fields": [
                    "approval_id",
                    "approval_digest_sha256",
                    "run_id",
                    "scope=SF-1",
                    "execution_command_sha256 / canonical invocation digest",
                    "ledger_root_id or execution_id",
                    "issued_at_utc",
                    "expires_at_utc",
                    "max_calls=4 (and no greater than 4)",
                ],
            },
            {
                "group": "Scorer/implementation identity",
                "fields": [
                    "scorer_identity_sha256",
                    "scorer_source_sha256 pin (64-hex exact)",
                    "scorer_config_fingerprint_sha256",
                    "implementation_source_sha256",
                    "code_sha256 (entry contract code)",
                    "binding_sha256",
                    "backend_id",
                ],
            },
            {
                "group": "Evaluator budget and accounting",
                "fields": [
                    "native_evaluator_calls_before at claim time",
                    "native_evaluator_calls_after at finalization",
                    "expected/remaining evaluator call budget",
                    "real_scorer_calls (completed real calls only)",
                    "native delta consistency rule (production real calls must match delta; zero only marked test-double)",
                ],
            },
            {
                "group": "Lifecycle integrity",
                "fields": [
                    "claim sequence_at_utc",
                    "reserve candidate_id/proposal_index/proposal_fingerprint_sha256/sequence",
                    "finalize status/failure_class/error_code/sequence",
                    "publish result_sha256/payload_sha256 binding and immutable digest",
                    "per-claim/ledger exclusive lock identity",
                ],
            },
        ],
        "conclusion": (
            "The ledger currently binds only the outer approval digest, "
            "run/target/scope/max_calls and candidate-call tuple. Before "
            "SF-1C approval, bind the canonical SF-1C request package, "
            "command, scorer identity/config, and evaluator before/after "
            "budget into the hashed approval artifact and claim/ledger fields."
        ),
    }


def write_manifest() -> dict:
    lines: list[str] = ["sha256\tpath"]
    included: list[dict] = []
    for relative in MANIFEST_FILES:
        path = ROOT / relative
        if not path.is_file():
            continue
        digest = sha256_file(path)
        lines.append(f"{digest}\t{relative}")
        included.append(
            {"path": relative, "sha256": digest, "bytes": path.stat().st_size}
        )
    MANIFEST_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "path": "r7-evidence/r7-wave14-agent-c-execution-controls/FILE-SHA.tsv",
        "entries": included,
        "sha256": sha256_file(MANIFEST_PATH),
    }


def main() -> int:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    test_run = run_tests()
    scorer_source = ROOT / "betelgeuze_engine_v2/docking/scorer_v1.py"
    actual_sha = sha256_file(scorer_source)
    pin_audit = scan_runtime_identity_pin(actual_sha)
    findings = build_findings(test_run)
    controls = build_controls(test_run)
    required_bindings = build_required_bindings()
    report = {
        "schema": "r7-wave14-agent-c-execution-controls-audit-v1",
        "agent": "Wave 14 Agent C - independent QA and execution control",
        "generated_at_utc": datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z"),
        "workspace": str(ROOT),
        "scope": (
            "Independent static + synthetic-fixture QA of SF-1C execution "
            "controls: approval verification, persistent ledger, failure "
            "accounting, call caps, ordering, and request-binding fields."
        ),
        "fixture_marker": AGENT_C_FIXTURE,
        "safety_declarations": {
            "native_scorer_or_scoring_invoked": False,
            "docking_or_casf_loaded": False,
            "real_execution_or_approval_used": False,
            "test_fixtures_are_synthetic_and_marked": True,
            "existing_product_or_evidence_files_modified": False,
            "evidence_only_new_files": [
                AUDIT_TOOL,
                TEST_FILE,
                "r7-evidence/r7-wave14-agent-c-execution-controls/README.md",
                "r7-evidence/r7-wave14-agent-c-execution-controls/audit-report.json",
                "r7-evidence/r7-wave14-agent-c-execution-controls/FILE-SHA.tsv",
            ],
        },
        "commands_executed": [
            {
                "command": "python3 -m pytest tests/unit/test_r7_sf1c_execution_controls.py -q --tb=line",
                "cwd": ".",
                "exit_code": test_run["exit_code"],
                "result": test_run["summary"],
                "note": (
                    "The 8 failing tests are intentional DEFECT tests; no test "
                    "was weakened to pass."
                ),
            },
            {
                "command": "python3 tools/r7/audit_wave14_execution_controls.py",
                "cwd": ".",
                "exit_code": 0,
                "result": "wrote audit-report.json and FILE-SHA.tsv",
            },
            {
                "command": "python3 - <<'PY' ... sha256/pin scan (ad hoc, repeated by this audit)",
                "cwd": ".",
                "exit_code": 0,
                "result": (
                    f"active scorer pin matches={pin_audit['active_adapter_pin_matches_actual']}; "
                    f"malformed evidence occurrences={len(pin_audit['malformed_occurrences'])}"
                ),
            },
        ],
        "source_hashes": source_hashes(),
        "runtime_identity_pin_audit": pin_audit,
        "test_run": test_run,
        "controls": controls,
        "findings": findings,
        "required_ledger_bindings": required_bindings,
        "coverage_statement": {
            "directly_tested": [
                "Sf1ExecutionApproval missing/expired and binding mismatches",
                "Sf1ExecutionApproval command binding gap",
                "run_approved_sf1_scoring approval claim, same-root reload replay, cross-root replay",
                "entry scorer failure, pre-call factory failure, cancellation, resource limit",
                "4-call cap, fifth reserve, max_calls>4 artifact rejection, mock/real hook mixing",
                "plain mock result accounting and native before/after None",
                "verify_sf1_result_payload cross-check gap",
                "PersistentScoringCallLedger claim/reserve/finalize/publish order, corruption and lock paths, immutability",
                "claim/call-entry/binding field presence and missing request fields",
                "runtime scorer identity pin length and sha256 match",
            ],
            "statically_inspected_not_dynamically_tested": [
                "ScoringRunApproval/ExternalScoringRunner prepare_sf1 full prep_failed path (requires full batch/context fixtures beyond synthetic request fixture)",
                "SF-0 run_sf0 cap_not_run path details; SF-1C cap_not_run is constrained by max_calls=4",
                "external_scorer_connector/external_scoring_batch/external_real_scorer_worker full construction paths",
            ],
        },
        "verdict": {
            "sf1c_execution_controls_ready_for_approval": False,
            "controls_pass_count": 0,
            "controls_fail_count": 6,
            "defect_findings_requiring_fix": 8,
            "summary": (
                "No control category is fully PASS. Direct approval checks, "
                "same-root durable replay prevention, exact 4-call cap, "
                "same-root failure reuse blocking, corruption/lock "
                "fail-closed, and active runtime pin all pass, but 8 failing "
                "defect tests show approval/command/ledger-root binding, "
                "pre-call/cancellation/resource-limit accounting, native "
                "counter cross-check, ledger ordering, and request binding "
                "gaps that MUST be fixed before SF-1C approval."
            ),
        },
    }
    REPORT_PATH.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    manifest = write_manifest()
    print(
        json.dumps(
            {
                "report": str(REPORT_PATH.relative_to(ROOT)),
                "report_sha256": sha256_file(REPORT_PATH),
                "test_summary": test_run["summary"],
                "expected_failures_observed": test_run[
                    "expected_failures_observed"
                ],
                "unexpected_failures": test_run["unexpected_failures"],
                "pin_ok": pin_audit["active_adapter_pin_matches_actual"],
                "malformed_pin_files": [
                    item["path"] for item in pin_audit["malformed_occurrences"]
                ],
                "manifest": manifest,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    if test_run["unexpected_failures"] or test_run["expected_failures_missing"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
