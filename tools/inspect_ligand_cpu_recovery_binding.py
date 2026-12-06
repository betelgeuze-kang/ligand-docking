"""Inspect pinned CPU recovery sources without importing or running them.

This is a source inventory, never a physical admission gate. It reads only the
manifest, selected source pins and source text; saved molecular inputs, leases,
ledgers and native libraries are not opened. The CLI has no execution option.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import sys


MANIFEST_PATH = Path("/home/betelgeuze/Documents/Codex/2026-10-13/task-2/CONTROL_DELIVERABLE_MANIFEST_R3.json")
# Independently measured from the retained R3 delivery on 2026-10-13.
MANIFEST_SHA256 = "385bdc1795de8154b828b0476720c3d62bfd20ba403e2229034da1738613d3bc"
MANIFEST_BYTES = 50384
MAX_FILE_BYTES = 1024 * 1024
SYMBOLS = {
    "candidate": ("ParallelCachedCandidate.__init__", "ParallelCachedCandidate.evaluate", "opt_in", "_evaluate_parallel"),
    "cache_restore": ("restore_cached_receptor_model",),
    "cache_build": ("CachedReceptorModel.evaluate", "prepare_cached_receptor_model"),
    "core": ("_Counter.reserve", "prepare_receptor_model"),
    "internal_prepare": ("prepare_ligand_internal_model", "PreparedLigandInternalModel.evaluate"),
    "extended_evaluator": ("ExtendedEvaluator.evaluate",),
}


class InspectionRefusal(ValueError):
    """An input identity or source structure failed closed."""


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise InspectionRefusal(message)


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _pin(document: dict) -> dict:
    _need(type(document) is dict, "file pin must be an object")
    path, size, digest = (document.get(key) for key in ("path", "bytes", "sha256"))
    _need(type(path) is str and Path(path).is_absolute(), "file pin needs an absolute path")
    _need(type(size) is int and 0 <= size <= MAX_FILE_BYTES, "file pin bytes must be a bounded integer")
    _need(type(digest) is str and re.fullmatch(r"[0-9a-f]{64}", digest) is not None, "invalid SHA256 pin")
    return {"path": path, "bytes": size, "sha256": digest}


def _read(pin: dict, verified: list) -> bytes:
    pin = _pin(pin)
    path = Path(pin["path"])
    _need(path.resolve(strict=True) == path and not path.is_symlink() and path.is_file(), "source path must be canonical and regular")
    with path.open("rb") as handle:
        raw = handle.read(MAX_FILE_BYTES + 1)
    _need(len(raw) == pin["bytes"] and _sha(raw) == pin["sha256"], "source bytes/SHA256 changed: " + str(path))
    verified.append(pin)
    return raw


def _json(raw: bytes) -> dict:
    def pairs(items):
        result = {}
        for key, value in items:
            _need(key not in result, "duplicate JSON key: " + key)
            result[key] = value
        return result

    def nonfinite(value):
        raise InspectionRefusal("nonfinite JSON number: " + value)

    result = json.loads(raw, object_pairs_hook=pairs, parse_constant=nonfinite)
    _need(type(result) is dict, "JSON document must be an object")
    return result


def _expect(document: dict, key: str, expected) -> None:
    value = document.get(key)
    _need(type(value) is type(expected) and value == expected, "unexpected strict role/value: " + key)


def _symbol(tree: ast.AST, name: str) -> ast.FunctionDef:
    node = tree
    for part in name.split("."):
        choices = [child for child in node.body if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == part]
        _need(len(choices) == 1, "missing/duplicate source symbol: " + name)
        node = choices[0]
    _need(isinstance(node, ast.FunctionDef), "ordinary function required: " + name)
    return node


def _calls(node: ast.AST) -> list[dict]:
    return [{"call": ast.unparse(child.func), "line": child.lineno}
            for child in ast.walk(node) if isinstance(child, ast.Call)]


def _has_expression(node: ast.AST, expression: str) -> bool:
    target = ast.dump(ast.parse(expression, mode="eval").body, include_attributes=False)
    return any(ast.dump(child, include_attributes=False) == target for child in ast.walk(node))


def _source(raw: bytes, role: str) -> tuple[ast.Module, dict]:
    tree = ast.parse(raw)
    imports = [{"statement": ast.unparse(node), "line": node.lineno}
               for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))]
    symbols = {}
    for name in SYMBOLS.get(role, ()):
        node = _symbol(tree, name)
        symbols[name] = {"first_line": node.lineno, "last_line": node.end_lineno,
                         "body_ast_sha256": _sha(ast.dump(ast.Module(body=node.body, type_ignores=[]), include_attributes=False).encode()),
                         "calls": _calls(node)}
    return tree, {"imports": imports, "symbols": symbols}


def _audit(manifest_pin: dict) -> dict:
    """Internal seam for synthetic source fixtures; never authorizes execution."""
    report = {"schema": "ligand_cpu_recovery_source_binding/1", "status": "SOURCE_AUDIT_REFUSED",
              "physical_launch_allowed": False, "runtime_imports": 0, "real_EF": 0,
              "native_API_calls": 0, "lease_or_registry_accesses": 0,
              "saved_molecular_inputs_opened": False, "verified_pins": [], "errors": []}
    try:
        verified = report["verified_pins"]
        manifest = _json(_read(manifest_pin, verified))
        for key, value in {"schema": "cpu_controls_followup_delivery/3", "launch_allowed": False,
                           "physical_execution_issued": False, "new_real_physical_EF": 0,
                           "accepted_native_index": 185, "test_counts_overlap_not_additive": True}.items():
            _expect(manifest, key, value)
        refs = manifest.get("refs")
        _need(type(refs) is list, "manifest refs must be a list")
        by_path = {}
        for ref in refs:
            # Only selected source files need the small read bound.
            _need(type(ref) is dict and type(ref.get("path")) is str, "invalid manifest ref")
            _need(ref["path"] not in by_path, "duplicate manifest source path")
            by_path[ref["path"]] = ref
        base = Path(manifest_pin["path"]).parent

        def retained(relative):
            path = str(base / relative)
            _need(path in by_path, "source missing from root manifest: " + relative)
            return _read(by_path[path], verified)

        inputs = _json(retained("schema-audit/first-comparison-inputs.json"))
        _expect(inputs, "schema", "genuine185_first_same_coordinate_comparison_source_audit/1")
        for key, value in {"native_API_calls": 0, "new_EF": 0, "owner_worker_main_calls": 0,
                           "registry_contents_accessed": False}.items():
            _expect(inputs, key, value)
        blockers = inputs["execution_blockers"]
        for key, value in {"source_parent_evaluation_count": 185, "source_parent_evaluation_cap": 185,
                           "remaining_old_authority": 0, "issued_comparison_admission": False,
                           "physical_call_allowed": False, "saved185_nm_key_in_original_exclusions": True,
                           "saved185_angstrom_key_in_original_exclusions": True}.items():
            _expect(blockers, key, value)
        selected = inputs["source_setup_contract_evidence"]["source_pins"]
        _need(type(selected) is dict and set(selected) == set(SYMBOLS) - {"candidate"}, "unexpected installed source roles")
        trees, evidence = {}, {}
        for role, pin in selected.items():
            trees[role], evidence[role] = _source(_read(pin, verified), role)
            evidence[role]["pin"] = _pin(pin)
        candidate = retained("recovery_parallel/provider_candidate/parallel_cached.py")
        trees["candidate"], evidence["candidate"] = _source(candidate, "candidate")
        provenance = _json(retained("recovery_parallel/provider_candidate/source_provenance.json"))
        _expect(provenance, "source_only", True)
        _expect(provenance, "physical_admission", False)
        source_refs = provenance.get("source_refs")
        _need(type(source_refs) is list and len(source_refs) == 3, "exact vendor source roster required")
        matches = []
        names = set()
        for ref in source_refs:
            original = _pin(ref)
            name = Path(original["path"]).name
            _need(name not in names, "duplicate vendor source role")
            names.add(name)
            relative = "recovery_parallel/provider_candidate/vendor/" + name
            copy_path = str(base / relative)
            _expect(ref, "candidate_copy", copy_path)
            copied = retained(relative)
            source = _read(original, verified)
            _need(source == copied, "vendor/original source bytes differ")
            ast.parse(copied)
            matches.append({"original": original["path"], "vendor": copy_path, "sha256": original["sha256"],
                            "source_bytes_equal": True, "loaded_class_identity_verified": False})
        _need(names == {"receptor_joint_cached_v1.py", "receptor_joint_v1.py", "receptor_parameter_packet_v1.py"}, "unexpected vendor source roster")
        for role in ("cache_build", "core"):
            pin = _pin(selected[role])
            _need(any(row["original"] == pin["path"] and row["sha256"] == pin["sha256"] for row in matches), "vendor source does not bind selected installed role")

        constructor = _symbol(trees["candidate"], "ParallelCachedCandidate.__init__")
        _need(_has_expression(constructor, "type(model) is _cached.CachedReceptorModel"), "exact candidate class guard missing")
        candidate_imports = {item["statement"] for item in evidence["candidate"]["imports"]}
        _need({"from .vendor import receptor_joint_cached_v1 as _cached", "from .vendor import receptor_joint_v1 as _core"} <= candidate_imports, "candidate vendor import binding changed")
        restore = _symbol(trees["cache_restore"], "restore_cached_receptor_model")
        restore_imports = {item["statement"] for item in evidence["cache_restore"]["imports"]}
        _need("from . import receptor_joint_cached_v1 as _cache" in restore_imports, "installed restore import binding changed")
        restore_calls = _calls(restore)
        forbidden = {"evaluate", "reserve", "grad", "backward", "prepare_cached_receptor_model", "build_compact_radius_graph", "_pair_chunk", "_bonded_chunk"}
        _need(not any(row["call"].split(".")[-1] in forbidden for row in restore_calls), "restore contains direct E/F or reservation calls")
        _need(sum(row["call"] == "_core.prepare_receptor_model" for row in restore_calls) == 1, "restore parameter prepare count changed")
        _need(_has_expression(restore, "object.__new__(_cache.CachedReceptorModel)"), "installed cache construction changed")
        _need(_has_expression(restore, "_core._integer(consumed_evaluations, 'consumed_evaluations', minimum=1, maximum=spec.max_evaluations)"), "restore original cap check changed")
        _need(_has_expression(restore, "_core._spec_document(spec)"), "restored model identity must retain its spec")
        _need(any(isinstance(node, ast.Assign) and isinstance(node.value, ast.Name) and node.value.id == "consumed_evaluations"
                  and any(ast.unparse(target) == "counter.count" for target in node.targets) for node in ast.walk(restore)), "restore high-water assignment missing")
        reserve = _symbol(trees["core"], "_Counter.reserve")
        _need(_has_expression(reserve, "self.count < cap"), "original counter cap guard missing")
        cached_evaluate = _symbol(trees["cache_build"], "CachedReceptorModel.evaluate")
        _need(_has_expression(cached_evaluate, "self._counter.reserve(self._spec.max_evaluations)"), "cached evaluator reservation changed")
        report.update(status="SOURCE_BINDING_INCOMPLETE", source_evidence=evidence, vendor_matches=matches,
                      class_binding={"candidate_requires_vendor_class": True, "installed_restore_constructs_installed_class": True,
                                     "loaded_class_identity_verified": False, "source_bytes_do_not_prove_class_identity": True},
                      original_budget={"consumed": 185, "cap": 185, "restored_high_water_preserved": True,
                                       "direct_evaluation_refused_at_cap": True, "fresh_diagnostic_budget_bridge_qualified": False},
                      cache_restore={"direct_EF_or_reservation_call_sites": 0, "parameter_prepare_call_sites": 1,
                                     "runtime_zero_EF_restore_qualified": False, "scope": "direct AST call sites; transitive/runtime behavior is unverified"},
                      blockers=["candidate_vendor_and_installed_class_binding_unqualified", "restored_original_budget_exhausted",
                                "fresh_same_coordinate_diagnostic_admission_unissued", "production_owner_lease_quota_cpu_contracts_unqualified"],
                      retained_delivery_blockers=manifest["remaining_blockers"],
                      next_step="Design and review the exact installed-class and fresh diagnostic admission binding while preserving the original185 counters and exclusions.")
    except (InspectionRefusal, OSError, ValueError, SyntaxError, KeyError, TypeError, AttributeError, RecursionError) as error:
        report["errors"].append(str(error))
    return report


def inspect_binding() -> dict:
    """Inspect the fixed retained delivery; byte pins cannot be relaxed by CLI."""
    return _audit({"path": str(MANIFEST_PATH), "bytes": MANIFEST_BYTES, "sha256": MANIFEST_SHA256})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Create a new report in repository artifacts or /tmp; existing files are refused")
    args = parser.parse_args(argv)
    report = inspect_binding()
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.output:
        path = args.output.absolute()
        roots = (Path(__file__).resolve().parents[1] / "artifacts", Path("/tmp"))
        _need(path.parent.resolve(strict=True) == path.parent and not path.is_symlink(), "canonical output directory required")
        _need(any(path.is_relative_to(root) for root in roots), "new output must be under repository artifacts or /tmp")
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
    else:
        sys.stdout.write(text)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
