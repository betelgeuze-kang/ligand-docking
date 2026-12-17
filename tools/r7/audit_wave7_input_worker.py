#!/usr/bin/env python3
"""Static Wave-7 audit: explicit-H input preparation and native scorer worker.

This tool reads Python sources as text and AST only.  It never imports the
product modules, loads a CASF complex, spawns a worker process, or calls a
scorer.  The cumulative evaluator call count is fixed at 104 and no call is
made or permitted by this audit.

Exit codes: 0 when every check passes, 1 when any check fails, 2 on usage or
I/O error.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

AUDIT_CONTRACT = "r7-wave7-input-worker-readiness-audit/1.0.0"
AUDIT_SCOPE = "static-readiness-audit"
EVALUATOR_GLOBAL_CALLS = 104

LIMITATIONS = (
    "Static source/AST audit only: no product module is imported, no CASF "
    "input is loaded, no worker process is spawned, and no scorer is called.",
    "Behavioral guarantees (process limits, timeouts, memory classification, "
    "single-use claim races) are exercised by the independent pytest suite; "
    "this report records their presence statically.",
    "The cumulative evaluator call count stays at 104; this audit makes no "
    "evaluator call and allows none.",
    "Child-process loaded native extension identity cannot be proven from "
    "static text alone; the adapter pins and worker response checks are "
    "reported as reviewed source facts.",
)

PRODUCT_FILES = (
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
    "betelgeuze_engine_v2/docking/scorer_resource_supervisor.py",
)

QA_TEST_FILES = (
    "tests/unit/test_r7_independent_wave7_explicit_h.py",
    "tests/unit/test_r7_independent_wave7_tamper.py",
    "tests/unit/test_r7_independent_wave7_candidates.py",
    "tests/unit/test_r7_independent_wave7_worker.py",
    "tests/unit/test_r7_independent_wave7_supervisor.py",
)

EXPECTED_PREPARATION_CONTRACT = "r7-sf1a-input-preparation/2.0.0"
EXPECTED_RUNNER_CONTRACT = "r7-sf1a-preparation-runner/1.0.0"
EXPECTED_APPROVAL_CONTRACT = "r7-sf1a-execution-approval/1.0.0"
EXPECTED_POLICY_PRESERVE = "r7-sf1a-preserve-explicit-h/1.0.0"
EXPECTED_POLICY_REBUILD = "r7-sf1a-rebuild-h-from-heavy/1.0.0"
EXPECTED_CANDIDATES = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
EXPECTED_REV7_ROWS_SHA = (
    "0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a"
)
EXPECTED_CASF = {
    "1gpk_ligand": "48613c7f493e0a8d575d7545009b7fdae577ee568aece4aee9f1a277b111f72d",
    "1gpk_159": "4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad",
    "1gpk_182": "c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038",
    "1gpk_194": "7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72",
    "1gpk_231": "747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe",
}
EXPECTED_MAPPING = {
    "1gpk_159": "2f009ea8af34219c9432a2ee965617600e84b811f276c7b6b1ff93d2570dd0b4",
    "1gpk_182": "82edaf39883b51890b53bbd56277a23d1dc50b5b8309e72130ce2663bde0424f",
    "1gpk_194": "3163bc79687c292fbe78c81b216a458c9b220fe51b77131d827f6ba8c72a4967",
    "1gpk_231": "e626e7a6dd364b67f36471b072cf16600658fd3f074e2f1d86a275bf4edb402e",
}
EXPECTED_FRAME_COMPLEX_SHA = (
    "e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08"
)
EXPECTED_FRAME_FREEZE_SHA = (
    "a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30"
)
EXPECTED_REFERENCE_MAPPING_SHA = (
    "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645"
)
EXPECTED_NATIVE_EXTENSION_SHA = (
    "c914ca62e3cbf9abc052462a386ad702025b2176c0dd3d726456ba1ca27eff3c"
)
EXPECTED_CARGO_LOCK_SHA = (
    "2b8cfac4162a1571c177ece26fe8e2b3ebea25306d87ce31f3243fe4e6e925d5"
)
EXPECTED_SCORER_SOURCE_SHA = (
    "2aec60852e4d2ef3f4f0a852181efdec648f8a4abeb8adcdb82d35f61799bd81"
)
EXPECTED_SUPERVISOR_CONTRACT = "r7-wave6-scorer-resource-supervisor/1.0.0"
EXPECTED_ACCOUNTING_CONTRACT = "r7-wave7-rlimit-as-accounting/1.0.0"
EXPECTED_WORKER_MODULE = "betelgeuze_engine_v2.docking.external_real_scorer_worker"
EXPECTED_WORKER_ATTR = "score_pose"
EXPECTED_WORKER_REQUEST_CONTRACT = "r7-sf1-native-scorer-worker-request/1.0.0"
EXPECTED_WORKER_RESPONSE_CONTRACT = "r7-sf1-native-scorer-worker-response/1.0.0"
FORBIDDEN_IMPORT_ROOTS = (
    "torch",
    "betelgeuze_engine_v2_native",
    "native_scorer",
    "rdkit",
    "numpy",
    "unittest.mock",
)

ADDRESS_SPACE_RESULT_FIELDS = (
    "address_space_limit_bytes",
    "effective_address_space_limit_bytes",
    "memory_limit_kind",
    "peak_rss_bytes",
    "accounting_contract",
)


class _Unresolved(Exception):
    pass


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load(root: Path, relative: str) -> tuple[Path | None, str | None, ast.AST | None]:
    path = root / relative
    if not path.is_file():
        return None, None, None
    text = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        tree = None
    return path, text, tree


def _eval(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise _Unresolved
    if isinstance(node, ast.Tuple):
        return tuple(_eval(item, env) for item in node.elts)
    if isinstance(node, ast.List):
        return [_eval(item, env) for item in node.elts]
    if isinstance(node, ast.Set):
        return {_eval(item, env) for item in node.elts}
    if isinstance(node, ast.Dict):
        return {
            _eval(key, env): _eval(value, env)
            for key, value in zip(node.keys, node.values)
        }
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval(node.operand, env)
    if isinstance(node, ast.Subscript):
        container = _eval(node.value, env)
        index = _eval(node.slice, env)
        try:
            return container[index]
        except (KeyError, IndexError, TypeError) as exc:
            raise _Unresolved from exc
    if isinstance(node, ast.BinOp):
        left = _eval(node.left, env)
        right = _eval(node.right, env)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Pow):
            return left**right
        if isinstance(node.op, ast.FloorDiv):
            return left // right
        if isinstance(node.op, ast.Mod):
            return left % right
        raise _Unresolved
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if (
            node.func.id in {"frozenset", "tuple", "list", "set", "dict"}
            and len(node.args) == 1
        ):
            value = _eval(node.args[0], env)
            converter = {
                "frozenset": frozenset,
                "tuple": tuple,
                "list": list,
                "set": set,
                "dict": dict,
            }[node.func.id]
            return converter(value)
    raise _Unresolved


def _constants(tree: ast.AST | None) -> dict[str, Any]:
    if tree is None or not isinstance(tree, ast.Module):
        return {}
    env: dict[str, Any] = {}
    for node in tree.body:
        targets: list[ast.AST] = []
        value: ast.AST | None = None
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value = node.value
        if value is None:
            continue
        for target in targets:
            if not isinstance(target, ast.Name):
                continue
            try:
                env[target.id] = _eval(value, env)
            except _Unresolved:
                continue
    return env


def _function(tree: ast.AST | None, name: str) -> ast.AST | None:
    if tree is None or not isinstance(tree, ast.Module):
        return None
    for node in tree.body:
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        ):
            return node
    return None


def _class(tree: ast.AST | None, name: str) -> ast.ClassDef | None:
    if tree is None or not isinstance(tree, ast.Module):
        return None
    for node in tree.body:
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


def _arg_names(node: ast.AST | None) -> tuple[str, ...]:
    if node is None or not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return ()
    args = node.args
    names = [arg.arg for arg in args.posonlyargs]
    names.extend(arg.arg for arg in args.args)
    names.extend(arg.arg for arg in args.kwonlyargs)
    return tuple(names)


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


def _segment(text: str | None, node: ast.AST | None) -> str:
    if text is None or node is None:
        return ""
    return ast.get_source_segment(text, node) or ""


def _import_modules(tree: ast.AST | None, *, top_level: bool) -> tuple[str, ...]:
    if tree is None or not isinstance(tree, ast.Module):
        return ()
    nodes = tree.body if top_level else list(ast.walk(tree))
    modules: list[str] = []
    for node in nodes:
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level
            if node.module:
                modules.append(prefix + node.module)
            else:
                modules.extend(prefix + alias.name for alias in node.names)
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
    return names


def _dataclass_field_names(cls: ast.ClassDef | None) -> tuple[str, ...]:
    if cls is None:
        return ()
    names: list[str] = []
    for node in cls.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    return tuple(names)


def _default_is_none(cls: ast.ClassDef | None, field_name: str) -> bool | None:
    if cls is None:
        return None
    for node in cls.body:
        if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name):
            continue
        if node.target.id != field_name:
            continue
        value = node.value
        if isinstance(value, ast.Constant) and value.value is None:
            return True
        if isinstance(value, ast.Call):
            for keyword in value.keywords:
                if keyword.arg == "default" and isinstance(keyword.value, ast.Constant):
                    return keyword.value.value is None
        return False
    return None


def _has_call(node: ast.AST | None, name: str) -> bool:
    return any(_call_name(call) == name for call in _calls(node))


def _call_lines(node: ast.AST | None, label: str) -> tuple[int, ...]:
    return tuple(call.lineno for call in _calls(node) if _call_name(call) == label)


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

    def add(self, check_id: str, ok: bool, detail: str) -> None:
        self.items.append(Check(check_id, bool(ok), detail))

    def failed(self) -> list[Check]:
        return [item for item in self.items if not item.ok]


def _compare(name: str, actual: Any, expected: Any) -> tuple[bool, str]:
    return actual == expected, f"{name}: observed={actual!r} expected={expected!r}"


def build_report(root: Path) -> dict[str, Any]:
    loaded: dict[str, tuple[Path | None, str | None, ast.AST | None]] = {}
    files: dict[str, dict[str, Any]] = {}
    for relative in PRODUCT_FILES:
        path, text, tree = _load(root, relative)
        loaded[relative] = (path, text, tree)
        if path is not None:
            files[relative] = {
                "bytes": path.stat().st_size,
                "sha256": _sha256_file(path),
            }

    def tree_of(suffix: str) -> ast.AST | None:
        for relative, (_, _, tree) in loaded.items():
            if relative.endswith(suffix):
                return tree
        return None

    def text_of(suffix: str) -> str:
        for relative, (_, text, _) in loaded.items():
            if relative.endswith(suffix):
                return text or ""
        return ""

    prep_tree = tree_of("r7_1gpk_preparation.py")
    runner_tree = tree_of("r7_1gpk_preparation_runner.py")
    worker_tree = tree_of("external_real_scorer_worker.py")
    adapter_tree = tree_of("external_real_scorer_adapter.py")
    entry_tree = tree_of("external_real_scorer_entry.py")
    supervisor_tree = tree_of("scorer_resource_supervisor.py")

    prep_src = text_of("r7_1gpk_preparation.py")
    runner_src = text_of("r7_1gpk_preparation_runner.py")
    worker_src = text_of("external_real_scorer_worker.py")
    adapter_src = text_of("external_real_scorer_adapter.py")
    entry_src = text_of("external_real_scorer_entry.py")
    supervisor_src = text_of("scorer_resource_supervisor.py")

    prep = _constants(prep_tree)
    runner = _constants(runner_tree)
    worker = _constants(worker_tree)
    adapter = _constants(adapter_tree)
    supervisor = _constants(supervisor_tree)

    checks = Checks()
    missing = [item for item, (path, _, _) in loaded.items() if path is None]
    checks.add(
        "FILES-PRESENT",
        not missing,
        "all Wave-7 product files present" if not missing else f"missing: {missing}",
    )

    # --- Input preparation: explicit-H compatibility -------------------------
    ok, detail = _compare(
        "PREPARATION_CONTRACT",
        prep.get("PREPARATION_CONTRACT"),
        EXPECTED_PREPARATION_CONTRACT,
    )
    ok2, detail2 = _compare(
        "RUNNER_CONTRACT", runner.get("RUNNER_CONTRACT"), EXPECTED_RUNNER_CONTRACT
    )
    ok3, detail3 = _compare(
        "SF1A_APPROVAL_CONTRACT",
        runner.get("SF1A_APPROVAL_CONTRACT"),
        EXPECTED_APPROVAL_CONTRACT,
    )
    ok4, detail4 = _compare(
        "RUNNER_SCORER_STATUS",
        runner.get("RUNNER_SCORER_STATUS"),
        "BLOCKED",
    )
    checks.add(
        "INPUT-CONTRACT",
        ok and ok2 and ok3 and ok4,
        "; ".join((detail, detail2, detail3, detail4)),
    )

    preserve = prep.get("PRESERVE_EXPLICIT_H")
    rebuild = prep.get("REBUILD_H_FROM_HEAVY")
    default_policy = prep.get("DEFAULT_PREPARATION_POLICY")
    policies = prep.get("SUPPORTED_PREPARATION_POLICIES")
    ok_policy = (
        preserve == EXPECTED_POLICY_PRESERVE
        and rebuild == EXPECTED_POLICY_REBUILD
        and default_policy == preserve
        and tuple(policies or ()) == (preserve, rebuild)
    )
    checks.add(
        "INPUT-POLICY",
        ok_policy,
        f"preserve={preserve!r} rebuild={rebuild!r} default={default_policy!r} "
        f"policies={policies!r}",
    )

    atom_counts = (
        prep.get("EXPECTED_CANDIDATE_ATOM_COUNT"),
        prep.get("EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT"),
        prep.get("EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT"),
        prep.get("EXPECTED_CANDIDATE_ELEMENT_COUNTS"),
        prep.get("EXPECTED_NET_CHARGE"),
    )
    expected_counts = (
        37,
        19,
        18,
        (("C", 15), ("H", 19), ("N", 2), ("O", 1)),
        1,
    )
    checks.add(
        "INPUT-ATOM-COUNTS",
        atom_counts == expected_counts,
        f"observed={atom_counts!r} expected={expected_counts!r}",
    )

    ok, detail = _compare(
        "REV7_ROWS_SHA256",
        prep.get("REV7_ROWS_SHA256"),
        EXPECTED_REV7_ROWS_SHA,
    )
    checks.add("INPUT-REV7-ROWS-SHA", ok, detail)

    ok, detail = _compare(
        "FROZEN_CASF_FILE_SHA256",
        prep.get("FROZEN_CASF_FILE_SHA256"),
        EXPECTED_CASF,
    )
    ok2 = (
        prep.get("REFERENCE_CASF_FILE_SHA256") == EXPECTED_CASF["1gpk_ligand"]
        and prep.get("REFERENCE_CASF_LIGAND_KEY") == "1gpk_ligand"
    )
    checks.add(
        "INPUT-CASF-ANCHORS",
        ok and ok2,
        detail + f"; reference_sha_ok={ok2}",
    )

    ok, detail = _compare(
        "APPROVED_REV7_MAPPING_SHAS",
        prep.get("APPROVED_REV7_MAPPING_SHAS"),
        EXPECTED_MAPPING,
    )
    checks.add("INPUT-MAPPING-ANCHORS", ok, detail)

    candidate_ids = prep.get("APPROVED_CANDIDATE_IDS")
    ok_set = (
        tuple(candidate_ids or ()) == EXPECTED_CANDIDATES
        and runner.get("EVALUATOR_CALLS_AT_WAVE7_AUTHORING") == 104
        and prep.get("EVALUATOR_GLOBAL_CALLS_AT_AUTHORING") == 104
        and prep.get("EVALUATOR_CALLS_THIS_CONTRACT") == 0
        and prep.get("REQUEST_STATUS") == "PENDING_APPROVAL"
        and prep.get("EXECUTION_STATUS") == "HOLD"
    )
    checks.add(
        "INPUT-CANDIDATE-SET",
        ok_set,
        f"candidates={candidate_ids!r} runner_evaluator="
        f"{runner.get('EVALUATOR_CALLS_AT_WAVE7_AUTHORING')!r} "
        f"prep_evaluator={prep.get('EVALUATOR_GLOBAL_CALLS_AT_AUTHORING')!r} "
        f"request={prep.get('REQUEST_STATUS')!r} execution="
        f"{prep.get('EXECUTION_STATUS')!r}",
    )

    frame_ok = (
        prep.get("FRAME_COMPLEX_SHA256") == EXPECTED_FRAME_COMPLEX_SHA
        and prep.get("FRAME_FREEZE_SHA256") == EXPECTED_FRAME_FREEZE_SHA
        and prep.get("REFERENCE_MAPPING_SHA256") == EXPECTED_REFERENCE_MAPPING_SHA
    )
    checks.add(
        "INPUT-FRAME-ANCHORS",
        frame_ok,
        f"frame_complex={prep.get('FRAME_COMPLEX_SHA256')!r} "
        f"frame_freeze={prep.get('FRAME_FREEZE_SHA256')!r} "
        f"reference_mapping={prep.get('REFERENCE_MAPPING_SHA256')!r}",
    )

    record_cls = _class(prep_tree, "CASFCandidateRecord")
    proposal_optional = _default_is_none(record_cls, "rev7_proposal_sha256")
    bind_fn = _function(prep_tree, "bind_candidates")
    proposal_param_optional = False
    if bind_fn is not None:
        proposal_param_optional = any(
            arg.arg == "proposal_sha256_by_candidate"
            and any(
                isinstance(default, ast.Constant) and default.value is None
                for default in [
                    bind_fn.args.kw_defaults[bind_fn.args.kwonlyargs.index(arg)]
                ]
            )
            for arg in bind_fn.args.kwonlyargs
        )
    explicit_fn = _function(prep_tree, "approved_candidate_set_with_proposals")
    checks.add(
        "INPUT-PROPOSAL-OPTIONAL",
        proposal_optional is True
        and proposal_param_optional
        and explicit_fn is not None,
        f"record_field_default_none={proposal_optional!r} "
        f"bind_override_default_none={proposal_param_optional!r} "
        f"explicit_override_api={explicit_fn is not None}",
    )

    assignment_values = re.findall(
        r"rev7_proposal_sha256\s*=\s*([^,\n)]+)", prep_src + "\n" + runner_src
    )
    allowed_values = {
        "None",
        "record.rev7_proposal_sha256",
        "prepared.rev7_proposal_sha256",
        "proposal_sha",
    }
    unexpected = [
        value.strip()
        for value in assignment_values
        if value.strip() not in allowed_values
    ]
    runner_has_proposal_backfill = bool(
        re.search(r"rev7_proposal_sha256\s*=\s*['\"]", runner_src)
    )
    verify_binding_fn = _function(runner_tree, "verify_frozen_bindings")
    binding_mentions_proposal = "rev7_proposal_sha256" in _segment(
        runner_src, verify_binding_fn
    )
    checks.add(
        "INPUT-NO-PROPOSAL-BACKFILL",
        not unexpected
        and not runner_has_proposal_backfill
        and not binding_mentions_proposal
        and runner.get("rev7_proposal_sha256") is None,
        f"unexpected_assignments={unexpected!r} "
        f"runner_string_backfill={runner_has_proposal_backfill} "
        f"binding_requires_proposal={binding_mentions_proposal} "
        f"runner_constant={runner.get('rev7_proposal_sha256')!r}",
    )

    scorer_block_fn = _function(runner_tree, "assert_scorer_blocked")
    runner_imports = " ".join(_import_modules(runner_tree, top_level=False)).lower()
    forbidden_imports_present = [
        root_word for root_word in FORBIDDEN_IMPORT_ROOTS if root_word in runner_imports
    ]
    forbidden_calls = [
        name
        for name in ("run_supervised_call", "score_pose")
        if _has_call(runner_tree, name)
    ]
    forbidden_names = sorted(
        _identifier_names(runner_tree)
        & {"NativeScorerV1", "ChemistryPoseScorerV1", "score_pose"}
    )
    checks.add(
        "INPUT-SCORER-BLOCKED",
        scorer_block_fn is not None
        and "SCORER_CALL_BLOCKED" in runner_src
        and "SCORER_CALL_BLOCKED" in _segment(runner_src, scorer_block_fn)
        and not forbidden_imports_present
        and not forbidden_calls
        and not forbidden_names,
        f"blocker={scorer_block_fn is not None} "
        f"forbidden_imports={forbidden_imports_present} "
        f"forbidden_calls={forbidden_calls} forbidden_names={forbidden_names}",
    )

    checks.add(
        "INPUT-CASF-LOADER-BLOCKED",
        _class(runner_tree, "BlockedRealCASFLoader") is not None
        and _class(runner_tree, "BlockedFrozenComplexProvider") is not None
        and "REAL_CASF_LOADING_BLOCKED" in runner_src,
        "blocked loader and frozen-complex provider classes present",
    )

    tuple_cls = _class(runner_tree, "CASFTwoMolTuple")
    tuple_fields = _dataclass_field_names(tuple_cls)
    tuple_ok = (
        tuple_fields
        == (
            "candidate_id",
            "file_sha256",
            "ligand_molecule",
            "pocket_molecule",
        )
        and "Mol0 is ligand, Mol1 is pocket diagnostics only" in runner_src
        and "pocket_diagnostics_only" in runner_src
        and runner.get("LIGAND_ROLE_INVALID") == "LIGAND_ROLE_INVALID"
        and runner.get("POCKET_ROLE_INVALID") == "POCKET_ROLE_INVALID"
        and runner.get("CASF_TUPLE_INVALID") == "CASF_TUPLE_INVALID"
    )
    checks.add(
        "INPUT-TUPLE-ROLES",
        tuple_ok,
        f"tuple_fields={tuple_fields}",
    )

    claim_fn = _function(runner_tree, "claim_single_use")
    claim_cls = _class(runner_tree, "FileSingleUseClaim")
    claim_segment = _segment(runner_src, _method(claim_cls, "claim_once"))
    claim_ok = (
        claim_fn is not None
        and claim_cls is not None
        and "O_EXCL" in claim_segment
        and "O_CREAT" in claim_segment
        and "0o600" in claim_segment
        and "CLAIM_ALREADY_CONSUMED" in claim_segment
        and "os.open(" in claim_segment
        and "fsync" in claim_segment
        and ".unlink(" not in claim_segment
        and "claim_once" in _segment(runner_src, claim_fn)
    )
    checks.add(
        "INPUT-SINGLE-USE-CLAIM",
        claim_ok,
        "O_CREAT|O_EXCL exclusive marker, 0o600 mode, no unlink in claim path",
    )

    runner_cls = _class(runner_tree, "SF1APreparationRunner")
    run_fn = _method(runner_cls, "run")
    preflight_lines = _call_lines(run_fn, "preflight")
    claim_lines = _call_lines(run_fn, "claim_single_use")
    preflight_before = bool(preflight_lines and claim_lines)
    if preflight_before:
        preflight_before = preflight_lines[0] < claim_lines[0]
    checks.add(
        "INPUT-PREFLIGHT-BEFORE-CLAIM",
        preflight_before and len(claim_lines) == 1,
        f"preflight_lines={preflight_lines} claim_lines={claim_lines}",
    )

    accounting_ok = all(
        token in runner_src
        for token in (
            "attempted_count",
            "completed_count",
            "failed_count",
            "failure_ledger.json",
            '"COMPLETED"',
            '"PARTIAL"',
            '"FAILED"',
            "scorer_called",
            "RUNNER_SCORER_STATUS",
        )
    )
    checks.add(
        "INPUT-FAILURE-ACCOUNTING",
        accounting_ok,
        "failure ledger counts and COMPLETED/PARTIAL/FAILED statuses present",
    )

    binding_segment = _segment(runner_src, verify_binding_fn)
    binding_ok = all(
        token in binding_segment
        for token in (
            "candidate_ids",
            "rev7_rows_sha256",
            "frame_complex_sha256",
            "frame_freeze_sha256",
            "reference_mapping_sha256",
            "CANDIDATE_ORDER_MISMATCH",
            "REV7_ROWS_SHA_MISMATCH",
            "FRAME_COMPLEX_SHA_MISMATCH",
            "FRAME_FREEZE_SHA_MISMATCH",
            "REFERENCE_MAPPING_SHA_MISMATCH",
        )
    )
    checks.add(
        "INPUT-APPROVAL-BINDINGS",
        binding_ok,
        "approval hash bindings and mismatch codes present in verify_frozen_bindings",
    )

    # --- Native scorer worker / adapter --------------------------------------
    worker_constants_ok = (
        worker.get("WORKER_MODULE") == EXPECTED_WORKER_MODULE
        and worker.get("WORKER_ATTR") == EXPECTED_WORKER_ATTR
        and worker.get("WORKER_REQUEST_CONTRACT") == EXPECTED_WORKER_REQUEST_CONTRACT
        and worker.get("WORKER_RESPONSE_CONTRACT") == EXPECTED_WORKER_RESPONSE_CONTRACT
    )
    score_pose = _function(worker_tree, "score_pose")
    checks.add(
        "WORKER-CONTRACTS",
        worker_constants_ok
        and score_pose is not None
        and tuple(_arg_names(score_pose)) == ("payload",)
        and "_run_worker(payload" in _segment(worker_src, score_pose),
        f"module={worker.get('WORKER_MODULE')!r} attr={worker.get('WORKER_ATTR')!r} "
        f"request={worker.get('WORKER_REQUEST_CONTRACT')!r} "
        f"response={worker.get('WORKER_RESPONSE_CONTRACT')!r}",
    )

    top_imports = " ".join(_import_modules(worker_tree, top_level=True)).lower()
    worker_forbidden_top = [
        root_word for root_word in FORBIDDEN_IMPORT_ROOTS if root_word in top_imports
    ]
    all_worker_imports = " ".join(_import_modules(worker_tree, top_level=False)).lower()
    worker_forbidden_any = [
        root_word
        for root_word in FORBIDDEN_IMPORT_ROOTS
        if root_word in all_worker_imports
    ]
    checks.add(
        "WORKER-TOP-LEVEL-IMPORTS",
        not worker_forbidden_top,
        f"top_level_imports={top_imports!r} "
        f"forbidden_top={worker_forbidden_top} forbidden_any={worker_forbidden_any}",
    )

    approved_path_ok = (
        "from .external_scorer_connector import REAL_SCORER_MODULE" in worker_src
        and "importlib.import_module(REAL_SCORER_MODULE)" in worker_src
        and "pin.verify()" in worker_src
        and "_validate_identity" in worker_src
        and "score_terms" in worker_src
        and "os.environ" not in worker_src
    )
    checks.add(
        "WORKER-APPROVED-PATH",
        approved_path_ok,
        "approved connector import, reviewed file checks, score_terms call, "
        "no environment-controlled module selection",
    )

    adapter_worker_ok = (
        adapter.get("APPROVED_WORKER_MODULE") == EXPECTED_WORKER_MODULE
        and adapter.get("APPROVED_WORKER_ATTR") == EXPECTED_WORKER_ATTR
        and adapter.get("APPROVED_WORKER_SEAMS")
        == frozenset({(EXPECTED_WORKER_MODULE, EXPECTED_WORKER_ATTR)})
        and _function(adapter_tree, "verify_approved_worker_identity") is not None
        and "SCORER_WORKER_NOT_APPROVED" in adapter_src
        and "approved production worker allowlist" in adapter_src
    )
    verify_worker_fn = _function(adapter_tree, "verify_approved_worker_identity")
    verify_worker_segment = _segment(adapter_src, verify_worker_fn)
    fragments_ok = (
        "for fragment in FORBIDDEN_WORKER_NAME_FRAGMENTS" in verify_worker_segment
        and "(worker_module, worker_attr) not in APPROVED_WORKER_SEAMS"
        in verify_worker_segment
    )
    worker_fragments = worker.get("FORBIDDEN_WORKER_NAME_FRAGMENTS")
    checks.add(
        "WORKER-FORBIDDEN-NAMES",
        adapter_worker_ok
        and fragments_ok
        and tuple(worker_fragments or ())
        == ("mock", "fake", "synthetic", "stub", "dummy"),
        f"worker_fragments={worker_fragments!r} "
        f"allowlist_check={adapter_worker_ok} fragment_gate={fragments_ok}",
    )

    pins_ok = (
        adapter.get("EXPECTED_NATIVE_EXTENSION_SHA256") == EXPECTED_NATIVE_EXTENSION_SHA
        and adapter.get("EXPECTED_CARGO_LOCK_SHA256") == EXPECTED_CARGO_LOCK_SHA
        and adapter.get("EXPECTED_SCORER_SOURCE_SHA256") == EXPECTED_SCORER_SOURCE_SHA
    )
    verify_native_fn = _function(adapter_tree, "verify_native_extension_identity")
    native_segment = _segment(adapter_src, verify_native_fn)
    native_ok = (
        verify_native_fn is not None
        and "sha256" in native_segment
        and "SCORER_IDENTITY_MISMATCH" in native_segment
        and "SCORER_IDENTITY_UNAVAILABLE" in native_segment
        and all(
            name in _arg_names(verify_native_fn)
            for name in (
                "extension_path",
                "cargo_lock_path",
                "scorer_source_path",
                "expected_extension_sha256",
                "expected_cargo_lock_sha256",
                "expected_scorer_source_sha256",
            )
        )
    )
    checks.add(
        "ADAPTER-PINS",
        pins_ok and native_ok,
        f"pins_ok={pins_ok} verify_native_identity_ok={native_ok}",
    )

    response_fn = _function(adapter_tree, "_verify_worker_response")
    response_segment = _segment(adapter_src, response_fn)
    response_ok = response_fn is not None and all(
        token in response_segment
        for token in (
            "WORKER_RESPONSE_CONTRACT",
            "result_digest_sha256",
            "worker_module",
            "worker_attr",
            "scorer_id",
            "scorer_version",
            "proposal_fingerprint_sha256",
            "context_fingerprint_sha256",
            "config_fingerprint_sha256",
            "backend_receipt_sha256",
            "verify_score_terms_binding",
            "_verify_terms_document",
            "_verify_receipt_projection",
        )
    )
    checks.add(
        "ADAPTER-RESPONSE-VALIDATION",
        response_ok,
        "worker response contract, digest, receipt and fingerprint validation present",
    )

    projection_fn = _function(adapter_tree, "_verify_receipt_projection")
    projection_segment = _segment(adapter_src, projection_fn)
    projection_ok = projection_fn is not None and all(
        token in projection_segment
        for token in (
            "receipt_sha256",
            "schema_id",
            "_sha256_json",
            "expected_sha256",
            "SCORER_RETURN_CONTRACT_VIOLATION",
        )
    )
    checks.add(
        "ADAPTER-RECEIPT-PROJECTION",
        projection_ok,
        "backend receipt projection validation present",
    )

    adapter_limit_ok = (
        adapter.get("SF1_MAX_ADDRESS_SPACE_BYTES") == 4 * 1024**3
        and adapter.get("SF1_MAX_RSS_BYTES")
        == adapter.get("SF1_MAX_ADDRESS_SPACE_BYTES")
        and "NOT a peak-RSS" in adapter_src
        and "memory_bytes=SF1_MAX_ADDRESS_SPACE_BYTES" in adapter_src
    )
    call_worker_fn = _function(adapter_tree, "_call_worker")
    call_worker_segment = _segment(adapter_src, call_worker_fn)
    checks.add(
        "ADAPTER-SUPERVISOR-CALL",
        adapter_limit_ok
        and "wall_seconds" in call_worker_segment
        and "memory_bytes=SF1_MAX_ADDRESS_SPACE_BYTES" in call_worker_segment,
        f"address_space_bytes={adapter.get('SF1_MAX_ADDRESS_SPACE_BYTES')!r} "
        f"rss_alias={adapter.get('SF1_MAX_RSS_BYTES')!r}",
    )

    validate_session = _function(adapter_tree, "_validate_session")
    session_segment = _segment(adapter_src, validate_session)
    production_factory = _function(adapter_tree, "build_production_scorer_factory")
    production_segment = _segment(adapter_src, production_factory)
    mock_reject_ok = (
        validate_session is not None
        and "SCORER_KIND_REAL" in session_segment
        and "SCORER_WORKER_NOT_APPROVED" in session_segment
        and "_validate_session(" in production_segment
        and _function(adapter_tree, "build_test_double_scorer_factory") is not None
    )
    checks.add(
        "ADAPTER-SESSION-REJECTS-MOCK",
        mock_reject_ok,
        "production factory calls _validate_session; real scorer_kind and "
        "approved worker seam required",
    )

    # --- Entry post-result validation and RLIMIT_AS terminology -------------
    production_check = _function(entry_tree, "_production_result_contract_violation")
    production_check_segment = _segment(entry_src, production_check)
    entry_validation_ok = (
        production_check is not None
        and "verify_sf1_result_payload" in entry_src
        and all(
            token in production_check_segment
            for token in (
                "SCORER_KIND_REAL",
                "native_called",
                "proposal_fingerprint_sha256",
                "context_fingerprint_sha256",
                "config_fingerprint_sha256",
                "backend_receipt_sha256",
                "verify_score_terms_binding",
            )
        )
        and "SCORE_CONTRACT_VIOLATION" in entry_src
    )
    checks.add(
        "ENTRY-POST-RESULT-VALIDATION",
        entry_validation_ok,
        "production ScoreResult contract, terms binding, and result payload "
        "verification present",
    )

    entry_lower = entry_src.lower()
    entry_terminology_ok = (
        "resident-set budget" not in entry_lower
        and "rss budget exceeded" not in entry_lower
        and ("address space" in entry_lower or "address_space" in entry_lower)
    )
    checks.add(
        "ENTRY-RLIMIT-AS-TERMINOLOGY",
        entry_terminology_ok,
        "entry must not call the 4 GiB RLIMIT_AS cap a resident/RSS budget; "
        "observed entry wording is reported separately as a product finding",
    )

    # --- Supervisor RLIMIT_AS accounting and backward compatibility ---------
    supervisor_contracts_ok = (
        supervisor.get("SUPERVISOR_CONTRACT") == EXPECTED_SUPERVISOR_CONTRACT
        and supervisor.get("ADDRESS_SPACE_ACCOUNTING_CONTRACT")
        == EXPECTED_ACCOUNTING_CONTRACT
    )
    checks.add(
        "SUPERVISOR-CONTRACTS",
        supervisor_contracts_ok,
        f"supervisor={supervisor.get('SUPERVISOR_CONTRACT')!r} "
        f"accounting={supervisor.get('ADDRESS_SPACE_ACCOUNTING_CONTRACT')!r}",
    )

    result_cls = _class(supervisor_tree, "SupervisedCallResult")
    result_fields = _dataclass_field_names(result_cls)
    fields_ok = (
        all(name in result_fields for name in ADDRESS_SPACE_RESULT_FIELDS)
        and _default_is_none(result_cls, "peak_rss_bytes") is True
        and "peak_rss_bytes must stay None" in supervisor_src
    )
    to_dict_fn = _method(result_cls, "to_dict")
    to_dict_segment = _segment(supervisor_src, to_dict_fn)
    serialization_ok = all(
        f'"{name}"' in to_dict_segment
        for name in (
            "address_space_limit_bytes",
            "effective_address_space_limit_bytes",
            "memory_limit_kind",
            "peak_rss_bytes",
            "accounting_contract",
            "memory_bytes",
            "limits_enforced",
        )
    )
    checks.add(
        "SUPERVISOR-FIELDS",
        fields_ok and serialization_ok,
        f"result_fields={result_fields} serialization_ok={serialization_ok}",
    )

    setrlimit_pos = supervisor_src.find("resource.setrlimit(resource.RLIMIT_AS")
    import_pos = supervisor_src.find("importlib.import_module(", setrlimit_pos + 1)
    semantics_ok = (
        setrlimit_pos != -1
        and import_pos != -1
        and setrlimit_pos < import_pos
        and "not RSS" in supervisor_src
        and "virtual address" in supervisor_src
        and "ru_maxrss" not in supervisor_src
        and "peak rss 4" not in supervisor_src.lower()
        and "rss budget" not in supervisor_src.lower()
    )
    checks.add(
        "SUPERVISOR-RLIMIT-AS-SEMANTICS",
        semantics_ok,
        f"setrlimit_pos={setrlimit_pos} import_pos={import_pos}",
    )

    validate_args = _function(supervisor_tree, "_validate_arguments")
    run_supervised = _function(supervisor_tree, "run_supervised_call")
    backcompat_ok = (
        "memory_bytes" in _arg_names(validate_args)
        and "address_space_limit_bytes" in _arg_names(validate_args)
        and "memory_bytes" in _arg_names(run_supervised)
        and "address_space_limit_bytes" in _arg_names(run_supervised)
        and '"memory_bytes"' in supervisor_src
        and '"address_space_limit_bytes"' in supervisor_src
        and "memory_bytes or address_space_limit_bytes is required" in supervisor_src
    )
    checks.add(
        "SUPERVISOR-BACKCOMPAT-KWARG",
        backcompat_ok,
        "legacy memory_bytes keyword retained; address_space_limit_bytes added",
    )

    limit_vocab_ok = all(
        token in supervisor_src
        for token in (
            '"ok"',
            '"timeout"',
            '"memory_exceeded"',
            '"crashed"',
            '"protocol_error"',
            '"limits_unavailable"',
        )
    )
    checks.add(
        "SUPERVISOR-LIMIT-VOCAB",
        limit_vocab_ok,
        "supervisor status vocabulary present (timeout/memory_exceeded/crashed/"
        "protocol_error/limits_unavailable/ok)",
    )

    qa_missing = [
        relative for relative in QA_TEST_FILES if not (root / relative).is_file()
    ]
    checks.add(
        "QA-TESTS-PRESENT",
        not qa_missing,
        "all five independent Wave-7 test files present"
        if not qa_missing
        else f"missing: {qa_missing}",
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
