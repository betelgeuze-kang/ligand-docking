#!/usr/bin/env python3
"""Independent, read-only QA for the R7 SF-1B Wave 13 approval package.

This tool never imports a product module and never executes scoring, docking,
minimization or a native worker.  Source contracts are read with ``ast`` from
the files; approval/readiness/baseline inputs are parsed as JSON or TSV.

Owned checks:
  * approval-request contract labels vs readiness expected values vs the
    actual constants in the source modules/registry (static, no execution);
  * tamper detection for one contract field at a time (mutation is in memory);
  * baseline SHA split: baseline_json_sha256 and baseline_file_manifest_sha256
    must both exist, be full 64-hex and match the actual files; the old
    ambiguous baseline_manifest_sha256 key is rejected;
  * evidence write guard: refuse an existing target with differing bytes and
    allow an identical rewrite idempotently (never performs a real write);
  * ownership-aware change-scope audit against a baseline SHA manifest.

Exit codes for ``audit`` and ``scope``: 0 = PASS, 1 = audit failure,
2 = invalid input/usage.  No code path in this tool invokes scoring/docking/
minimization/worker code.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_CONTRACT = "r7-sf1b-wave13-independent-qa/1.0.0"
REPORT_CONTRACT = "r7-sf1b-wave13-independent-qa-report/1.0.0"
GUARD_CONTRACT = "r7-sf1b-evidence-write-guard/1.0.0"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
HEX64 = 64

ALLOWED_TOOL_IMPORTS = frozenset(
    {
        "__future__",
        "argparse",
        "ast",
        "fnmatch",
        "hashlib",
        "json",
        "os",
        "pathlib",
        "re",
        "sys",
        "typing",
    }
)

# Labels in approval-request.json["contracts"] and how the readiness report
# spells each expected value.  ``reentry_cli`` is stored separately in
# readiness source.reentry_cli_contract (and, in Wave 13, also in
# source.contracts.sf1b_reentry_cli_contract).
CONTRACT_SPECS: tuple[dict[str, str], ...] = (
    {
        "label": "sf1b_context",
        "readiness_label": "sf1b_prepared_context_contract",
        "source_key": "prepared_context",
        "module": "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context",
        "attr": "CONTEXT_CONTRACT",
    },
    {
        "label": "context_conversion",
        "readiness_label": "sf1b_prepared_all_atom_conversion_contract",
        "source_key": "prepared_context",
        "module": "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context",
        "attr": "CONVERSION_CONTRACT",
    },
    {
        "label": "proposal_binding",
        "readiness_label": "sf1b_candidate_proposal_binding_contract",
        "source_key": "prepared_context",
        "module": "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context",
        "attr": "PROPOSAL_BINDING_CONTRACT",
    },
    {
        "label": "worker_serialization_dry_run",
        "readiness_label": "sf1b_worker_serialization_dry_run_contract",
        "source_key": "prepared_context",
        "module": "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context",
        "attr": "DRY_RUN_CONTRACT",
    },
    {
        "label": "prepared_run_context",
        "readiness_label": "sf1b_prepared_run_context_contract",
        "source_key": "prepared_run",
        "module": "betelgeuze_engine_v2.docking.r7_sf1b_prepared_run",
        "attr": "PREPARED_RUN_CONTEXT_CONTRACT",
    },
    {
        "label": "reentry_cli",
        "readiness_label": "",
        "source_key": "reentry_cli",
        "module": "tools.r7.run_sf1b_prepared_reentry",
        "attr": "REENTRY_CONTRACT",
    },
)

SOURCE_KEY_RELATIVE_PATHS: dict[str, str] = {
    "prepared_context": (
        "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py"
    ),
    "prepared_run": "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py",
    "registry": "betelgeuze_engine_v2/docking/r7_sf1b_contract_registry.py",
    "reentry_cli": "tools/r7/run_sf1b_prepared_reentry.py",
}

SOURCE_MODULE_KEYS: dict[str, str] = {
    "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context": "prepared_context",
    "betelgeuze_engine_v2.docking.r7_sf1b_prepared_run": "prepared_run",
    "betelgeuze_engine_v2.docking.r7_sf1b_contract_registry": "registry",
}

PRUNE_DIRS = frozenset(
    {
        ".git",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
        "venv",
        "node_modules",
    }
)


class AuditInputError(Exception):
    """Invalid invocation or unreadable/unparseable top-level input."""


class ManifestError(Exception):
    """Malformed SHA manifest (fail closed)."""


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | os.PathLike[str]) -> str:
    p = Path(path)
    try:
        return sha256_bytes(p.read_bytes())
    except OSError as exc:
        raise AuditInputError(f"cannot read {p}: {exc}") from exc


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def _failure(code: str, field: str, detail: str, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"code": code, "field": field, "detail": detail}
    for key, value in extra.items():
        if value is not None:
            out[key] = value
    return out


def _dig(data: Any, path: Sequence[str], default: Any = None) -> Any:
    current = data
    for part in path:
        if not isinstance(current, dict) or part not in current:
            return default
        current = current[part]
    return current


def _deep_copy(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _deep_copy(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_deep_copy(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_deep_copy(v) for v in value)
    return value


def deep_merge(base: Any, patch: Any) -> Any:
    """Recursively merge *patch* onto *base* without mutating either."""
    if isinstance(base, dict) and isinstance(patch, dict):
        merged = {k: _deep_copy(v) for k, v in base.items()}
        for key, value in patch.items():
            if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
                merged[key] = deep_merge(merged[key], value)
            else:
                merged[key] = _deep_copy(value)
        return merged
    return _deep_copy(patch)


def _collect_mutation_changes(
    target: str,
    patch: Any,
    old: Any,
    prefix: str = "",
    changes: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if changes is None:
        changes = []
    if not isinstance(patch, dict):
        before = _deep_copy(old)
        changes.append(
            {
                "target": target,
                "path": prefix or "$",
                "field": prefix.split(".")[-1] if prefix else "$",
                "before": before,
                "after": _deep_copy(patch),
            }
        )
        return changes
    old_dict = old if isinstance(old, dict) else {}
    for key, value in patch.items():
        child_prefix = f"{prefix}.{key}" if prefix else key
        old_child = old_dict.get(key) if key in old_dict else None
        if isinstance(value, dict) and isinstance(old_child, dict):
            _collect_mutation_changes(
                target, value, old_child, child_prefix, changes
            )
        else:
            if key in old_dict and old_child == value:
                continue
            changes.append(
                {
                    "target": target,
                    "path": child_prefix,
                    "field": key,
                    "before": _deep_copy(old_child) if key in old_dict else None,
                    "after": _deep_copy(value),
                }
            )
    return changes


def apply_mutation(
    approval: dict[str, Any],
    readiness: dict[str, Any],
    mutation: Any,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Apply an in-memory mutation spec; return new payloads and change list.

    A spec is either ``{"approval": {...}, "readiness": {...}}`` (either key
    optional) or a bare mapping treated as an approval-request mutation.  The
    real files on disk are never touched.
    """
    if mutation is None:
        return approval, readiness, []
    if isinstance(mutation, str):
        try:
            mutation = json.loads(mutation)
        except json.JSONDecodeError as exc:
            raise AuditInputError(f"mutation JSON is invalid: {exc}") from exc
    if not isinstance(mutation, dict):
        raise AuditInputError("mutation spec must be a JSON object")
    new_approval = approval
    new_readiness = readiness
    changes: list[dict[str, Any]] = []
    if not mutation:
        return approval, readiness, []
    if set(mutation) <= {"approval", "readiness"}:
        if "approval" in mutation:
            if not isinstance(mutation["approval"], dict):
                raise AuditInputError("mutation.approval must be an object")
            new_approval = deep_merge(approval, mutation["approval"])
            changes.extend(
                _collect_mutation_changes(
                    "approval", mutation["approval"], approval
                )
            )
        if "readiness" in mutation:
            if not isinstance(mutation["readiness"], dict):
                raise AuditInputError("mutation.readiness must be an object")
            new_readiness = deep_merge(readiness, mutation["readiness"])
            changes.extend(
                _collect_mutation_changes(
                    "readiness", mutation["readiness"], readiness
                )
            )
    else:
        new_approval = deep_merge(approval, mutation)
        changes.extend(_collect_mutation_changes("approval", mutation, approval))
    return new_approval, new_readiness, changes


def _walk_key_paths(
    data: Any, key_name: str, prefix: str = ""
) -> list[tuple[str, Any]]:
    found: list[tuple[str, Any]] = []
    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if key == key_name:
                found.append((path, value))
            found.extend(_walk_key_paths(value, key_name, path))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            path = f"{prefix}[{index}]"
            found.extend(_walk_key_paths(value, key_name, path))
    return found


def _load_json_file(path: str | os.PathLike[str], label: str) -> dict[str, Any]:
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise AuditInputError(f"cannot read {label} {p}: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AuditInputError(f"{label} {p} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise AuditInputError(f"{label} {p} must contain a JSON object")
    return data


def _coerce_mapping_payload(
    value: Any,
    label: str,
    *,
    allow_inline_json: bool = False,
    allow_dict: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (payload, input_metadata)."""
    if allow_dict and isinstance(value, dict):
        return value, {
            "name": label,
            "path": None,
            "inline": True,
            "sha256": sha256_text(
                json.dumps(value, ensure_ascii=False, sort_keys=True)
            ),
        }
    if isinstance(value, str) and allow_inline_json and value.lstrip().startswith("{"):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise AuditInputError(f"{label} inline JSON is invalid: {exc}") from exc
        if not isinstance(parsed, dict):
            raise AuditInputError(f"{label} inline JSON must be an object")
        return parsed, {
            "name": label,
            "path": None,
            "inline": True,
            "sha256": sha256_text(value),
        }
    if isinstance(value, (str, os.PathLike)):
        p = Path(value)
        data = _load_json_file(p, label)
        return data, {
            "name": label,
            "path": str(p.resolve()),
            "sha256": sha256_file(p),
        }
    raise AuditInputError(f"{label} must be a JSON object or a path")


# ---------------------------------------------------------------------------
# Static source contract resolution (no imports / no execution)
# ---------------------------------------------------------------------------

_UNRESOLVED = object()


class _ModuleRef:
    __slots__ = ("module",)

    def __init__(self, module: str) -> None:
        self.module = module


class _SymbolRef:
    __slots__ = ("module", "name")

    def __init__(self, module: str, name: str) -> None:
        self.module = module
        self.name = name


class StaticSourceResolver:
    """Resolve module-level source constants using only ``ast``.

    Imports are resolved by mapping known module names / paths and parsing
    those files too.  Nothing is imported or executed.  Any unresolved
    constant is returned as ``_UNRESOLVED`` (fail closed by callers).
    """

    def __init__(
        self,
        *,
        source_root: str | os.PathLike[str] | None = None,
        source_files: Sequence[str | os.PathLike[str]] | str | os.PathLike[str] | None = None,
    ) -> None:
        self.source_root = (
            Path(source_root).resolve() if source_root is not None else None
        )
        if isinstance(source_files, (str, os.PathLike)):
            source_files = [source_files]
        self.source_files = [
            Path(p).resolve() for p in (source_files or ())
        ]
        self.explicit_by_key: dict[str, Path] = {}
        self.explicit_by_module: dict[str, Path] = {}
        self.parse_errors: list[str] = []
        self._env_cache: dict[tuple[Path, str | None], dict[str, Any]] = {}
        self._symbol_cache: dict[tuple[str, str], Any] = {}

        basename_to_key = {
            Path(rel).name: key
            for key, rel in SOURCE_KEY_RELATIVE_PATHS.items()
        }
        basename_to_module = {
            Path(rel).name: module
            for module, rel in (
                (module, SOURCE_KEY_RELATIVE_PATHS[key])
                for module, key in SOURCE_MODULE_KEYS.items()
            )
        }
        for path in self.source_files:
            if not path.is_file():
                self.parse_errors.append(f"source file does not exist: {path}")
                continue
            key = basename_to_key.get(path.name)
            if key is not None:
                self.explicit_by_key[key] = path
            else:
                self.parse_errors.append(
                    f"unknown source file name (expected one of "
                    f"{sorted(basename_to_key)}): {path}"
                )
            module = basename_to_module.get(path.name)
            if module is not None:
                self.explicit_by_module[module] = path

    # -- path lookup -------------------------------------------------------

    def module_path(self, module: str) -> Path | None:
        if module in self.explicit_by_module:
            return self.explicit_by_module[module]
        if self.source_root is not None:
            rel = module.replace(".", "/")
            file_path = self.source_root / f"{rel}.py"
            if file_path.is_file():
                return file_path.resolve()
            package_path = self.source_root / rel / "__init__.py"
            if package_path.is_file():
                return package_path.resolve()
        return None

    def path_for_key(self, key: str) -> Path | None:
        if key in self.explicit_by_key:
            return self.explicit_by_key[key]
        if self.source_root is not None:
            candidate = self.source_root / SOURCE_KEY_RELATIVE_PATHS[key]
            if candidate.is_file():
                return candidate.resolve()
        return None

    def module_name_for_key(self, key: str) -> str | None:
        for module, module_key in SOURCE_MODULE_KEYS.items():
            if module_key == key:
                return module
        return None

    # -- static evaluation -------------------------------------------------

    def _env_for_path(
        self,
        path: Path,
        module_name: str | None,
        stack: frozenset[tuple[str, Any]],
    ) -> dict[str, Any]:
        cache_key = (path, module_name)
        if cache_key in self._env_cache:
            return self._env_cache[cache_key]
        file_token = ("file", str(path))
        if file_token in stack:
            return {}
        local_stack = stack | {file_token}
        try:
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text, filename=str(path))
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            self.parse_errors.append(f"{path}: {type(exc).__name__}: {exc}")
            env: dict[str, Any] = {}
            self._env_cache[cache_key] = env
            return env

        env = {}
        self._env_cache[cache_key] = env

        # Imports first so module-level assignments can reference them.
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        env[alias.asname] = _ModuleRef(alias.name)
                    else:
                        root = alias.name.split(".")[0]
                        env[root] = _ModuleRef(root)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    package_parts = (module_name or "").split(".")[:-1]
                    drop = node.level - 1
                    if drop > 0:
                        package_parts = (
                            package_parts[:-drop]
                            if drop <= len(package_parts)
                            else []
                        )
                    parts = package_parts + ([base] if base else [])
                    base = ".".join(part for part in parts if part)
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    local_name = alias.asname or alias.name
                    full = f"{base}.{alias.name}" if base else alias.name
                    if self.module_path(full) is not None:
                        env[local_name] = _ModuleRef(full)
                    else:
                        env[local_name] = _SymbolRef(base, alias.name)

        for node in tree.body:
            if isinstance(node, ast.Assign):
                value = self._eval(node.value, env, local_stack)
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        env[target.id] = value
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.value is not None
            ):
                env[node.target.id] = self._eval(node.value, env, local_stack)
        return env

    def _lookup_symbol(
        self,
        module: str,
        symbol: str,
        stack: frozenset[tuple[str, Any]],
    ) -> Any:
        cache_key = (module, symbol)
        if cache_key in self._symbol_cache:
            return self._symbol_cache[cache_key]
        token = ("symbol", module, symbol)
        if token in stack:
            return _UNRESOLVED
        path = self.module_path(module)
        if path is None:
            return _UNRESOLVED
        env = self._env_for_path(path, module, stack | {token})
        if symbol not in env:
            return _UNRESOLVED
        value = self._resolve_value(env[symbol], stack | {token})
        if value is not _UNRESOLVED:
            if isinstance(value, (str, int, float, bool)) or value is None or isinstance(
                value, (dict, list, tuple)
            ):
                self._symbol_cache[cache_key] = _deep_copy(value)
                return self._symbol_cache[cache_key]
            return value
        return _UNRESOLVED

    def _resolve_value(
        self, value: Any, stack: frozenset[tuple[str, Any]]
    ) -> Any:
        if isinstance(value, _SymbolRef):
            if not value.module:
                return _UNRESOLVED
            return self._lookup_symbol(value.module, value.name, stack)
        if isinstance(value, _ModuleRef):
            return value
        if value is _UNRESOLVED:
            return _UNRESOLVED
        return value

    def _eval(
        self,
        node: ast.AST,
        env: dict[str, Any],
        stack: frozenset[tuple[str, Any]],
    ) -> Any:
        if isinstance(node, ast.Constant):
            value = node.value
            if isinstance(value, (str, int, float, bool)) or value is None:
                return value
            return _UNRESOLVED
        if isinstance(node, ast.Name):
            if node.id not in env:
                return _UNRESOLVED
            return self._resolve_value(env[node.id], stack)
        if isinstance(node, ast.Attribute):
            base = self._eval(node.value, env, stack)
            if isinstance(base, _ModuleRef):
                return self._lookup_symbol(base.module, node.attr, stack)
            return _UNRESOLVED
        if isinstance(node, ast.Dict):
            out: dict[Any, Any] = {}
            for key_node, value_node in zip(node.keys, node.values):
                if key_node is None:
                    return _UNRESOLVED
                key = self._eval(key_node, env, stack)
                value = self._eval(value_node, env, stack)
                if key is _UNRESOLVED or value is _UNRESOLVED:
                    return _UNRESOLVED
                if isinstance(key, (str, int, float, bool, tuple)):
                    out[key] = value
                else:
                    return _UNRESOLVED
            return out
        if isinstance(node, (ast.List, ast.Tuple)):
            values = [self._eval(item, env, stack) for item in node.elts]
            if any(value is _UNRESOLVED for value in values):
                return _UNRESOLVED
            return values if isinstance(node, ast.List) else tuple(values)
        if isinstance(node, ast.Subscript):
            base = self._eval(node.value, env, stack)
            index = self._eval(node.slice, env, stack)
            if base is _UNRESOLVED or index is _UNRESOLVED:
                return _UNRESOLVED
            try:
                return base[index]
            except (KeyError, IndexError, TypeError):
                return _UNRESOLVED
        if isinstance(node, ast.UnaryOp) and isinstance(
            node.op, (ast.USub, ast.UAdd)
        ):
            operand = self._eval(node.operand, env, stack)
            if isinstance(operand, (int, float)) and not isinstance(operand, bool):
                return -operand if isinstance(node.op, ast.USub) else operand
            return _UNRESOLVED
        return _UNRESOLVED

    # -- public resolution -------------------------------------------------

    def resolve_file_constants(
        self, key: str, attrs: Sequence[str]
    ) -> dict[str, Any]:
        path = self.path_for_key(key)
        result: dict[str, Any] = {
            "key": key,
            "path": str(path) if path is not None else None,
            "ok": False,
            "values": {},
            "reason": None,
        }
        if path is None:
            result["reason"] = (
                f"source file for {key!r} not found "
                f"(expected {SOURCE_KEY_RELATIVE_PATHS[key]})"
            )
            return result
        module_name = self.module_name_for_key(key)
        # The CLI file is executed as a script; its relative imports are not
        # expected.  Other files are parsed under their package module name.
        env = self._env_for_path(path, module_name, frozenset())
        unresolved_attrs: list[str] = []
        for attr in attrs:
            if attr not in env:
                unresolved_attrs.append(attr)
                continue
            value = self._resolve_value(env[attr], frozenset())
            if value is _UNRESOLVED:
                unresolved_attrs.append(attr)
            else:
                result["values"][attr] = value
        if unresolved_attrs:
            errors = [e for e in self.parse_errors if str(path) in e]
            result["reason"] = (
                f"unresolved constants {unresolved_attrs} in {path}"
                + (f" ({'; '.join(errors)})" if errors else "")
            )
            return result
        result["ok"] = True
        return result


def resolve_source_contracts(
    *,
    source_root: str | os.PathLike[str] | None = None,
    source_files: Sequence[str | os.PathLike[str]] | str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Return statically resolved source contract values for all 6 labels."""
    if source_root is not None and not Path(source_root).is_dir():
        raise AuditInputError(
            f"source root is not a directory: {source_root}"
        )
    resolver = StaticSourceResolver(
        source_root=source_root, source_files=source_files
    )
    failures: list[dict[str, Any]] = []
    contracts: dict[str, str | None] = {}
    details: dict[str, Any] = {}
    by_key: dict[str, Any] = {}
    for spec in CONTRACT_SPECS:
        key = spec["source_key"]
        if key not in by_key:
            attrs = [
                s["attr"] for s in CONTRACT_SPECS if s["source_key"] == key
            ]
            if key == "registry":
                attrs = ["SF1B_APPROVAL_CONTRACTS", "REENTRY_CLI_CONTRACT"]
            by_key[key] = resolver.resolve_file_constants(key, attrs)
        resolved = by_key[key]
        value = resolved["values"].get(spec["attr"])
        if not resolved["ok"] or not isinstance(value, str) or not value:
            contracts[spec["label"]] = None
            failures.append(
                _failure(
                    "SOURCE_CONTRACT_UNRESOLVED",
                    spec["label"],
                    resolved.get("reason")
                    or f"source constant {spec['attr']} is not a non-empty string",
                    path=resolved.get("path"),
                    attr=spec["attr"],
                )
            )
        else:
            contracts[spec["label"]] = value
        details[spec["label"]] = {
            "label": spec["label"],
            "source_value": contracts[spec["label"]],
            "source_key": key,
            "source_path": resolved.get("path"),
            "source_attr": spec["attr"],
        }

    registry_report: dict[str, Any] = {
        "present": False,
        "ok": True,
        "path": None,
        "values": {},
        "failures": [],
    }
    registry_key = "registry"
    registry_path = resolver.path_for_key(registry_key)
    if registry_path is not None:
        registry_report["present"] = True
        registry_report["path"] = str(registry_path)
        resolved = resolver.resolve_file_constants(
            registry_key, ["SF1B_APPROVAL_CONTRACTS", "REENTRY_CLI_CONTRACT"]
        )
        registry_report["values"] = resolved["values"]
        if not resolved["ok"]:
            failures.append(
                _failure(
                    "REGISTRY_CONTRACT_UNRESOLVED",
                    "registry",
                    resolved.get("reason") or "registry constants unresolved",
                    path=str(registry_path),
                )
            )
        mapping = resolved["values"].get("SF1B_APPROVAL_CONTRACTS")
        if isinstance(mapping, dict):
            for spec in CONTRACT_SPECS:
                label = spec["label"]
                reg_value = mapping.get(label)
                source_value = contracts.get(label)
                if reg_value != source_value:
                    failures.append(
                        _failure(
                            "REGISTRY_SOURCE_CONTRACT_MISMATCH",
                            label,
                            "registry SF1B_APPROVAL_CONTRACTS does not match "
                            "the source module constant",
                            before=source_value,
                            after=reg_value,
                            registry_path=str(registry_path),
                        )
                    )
            extra = sorted(set(mapping) - {s["label"] for s in CONTRACT_SPECS})
            for label in extra:
                failures.append(
                    _failure(
                        "REGISTRY_UNEXPECTED_CONTRACT_LABEL",
                        label,
                        "registry exposes an unexpected approval contract label",
                        after=mapping.get(label),
                    )
                )
        elif resolved["ok"]:
            failures.append(
                _failure(
                    "REGISTRY_MAPPING_INVALID",
                    "SF1B_APPROVAL_CONTRACTS",
                    "registry SF1B_APPROVAL_CONTRACTS is not a mapping",
                    path=str(registry_path),
                )
            )
        reentry_registry_value = resolved["values"].get("REENTRY_CLI_CONTRACT")
        if reentry_registry_value != contracts.get("reentry_cli"):
            failures.append(
                _failure(
                    "REGISTRY_SOURCE_CONTRACT_MISMATCH",
                    "reentry_cli",
                    "registry REENTRY_CLI_CONTRACT does not match the CLI "
                    "REENTRY_CONTRACT",
                    before=contracts.get("reentry_cli"),
                    after=reentry_registry_value,
                    registry_path=str(registry_path),
                )
            )
    registry_report["failures"] = [
        failure
        for failure in failures
        if failure["code"].startswith("REGISTRY_")
    ]
    registry_report["ok"] = not registry_report["failures"]

    return {
        "checked": True,
        "ok": not failures,
        "source_root": str(resolver.source_root) if resolver.source_root else None,
        "source_files": [str(p) for p in resolver.source_files],
        "contracts": contracts,
        "details": details,
        "registry": registry_report,
        "parse_errors": list(resolver.parse_errors),
        "failures": failures,
    }


# ---------------------------------------------------------------------------
# Contract audit
# ---------------------------------------------------------------------------


def audit_contracts(
    approval: dict[str, Any],
    readiness: dict[str, Any],
    source_resolution: dict[str, Any],
) -> dict[str, Any]:
    """Compare approval contracts, readiness expectations and source values."""
    failures: list[dict[str, Any]] = []
    labels_report: dict[str, Any] = {}

    approval_contracts = approval.get("contracts")
    approval_contracts_ok = isinstance(approval_contracts, dict)
    if not approval_contracts_ok:
        failures.append(
            _failure(
                "APPROVAL_CONTRACTS_MISSING",
                "contracts",
                "approval-request.json['contracts'] must be an object",
            )
        )
        approval_contracts = {}
    else:
        expected_labels = {s["label"] for s in CONTRACT_SPECS}
        extra = sorted(set(approval_contracts) - expected_labels)
        for label in extra:
            failures.append(
                _failure(
                    "UNKNOWN_APPROVAL_CONTRACT_LABEL",
                    label,
                    "approval request contains a contract label outside the "
                    "six governed SF-1B approval contracts",
                    after=approval_contracts.get(label),
                )
            )

    readiness_source = readiness.get("source") if isinstance(readiness, dict) else None
    if not isinstance(readiness_source, dict):
        failures.append(
            _failure(
                "READINESS_SOURCE_MISSING",
                "source",
                "readiness.json['source'] must be an object",
            )
        )
        readiness_source = {}
    readiness_contracts = readiness_source.get("contracts")
    if not isinstance(readiness_contracts, dict):
        failures.append(
            _failure(
                "READINESS_CONTRACTS_MISSING",
                "source.contracts",
                "readiness source.contracts must be an object",
            )
        )
        readiness_contracts = {}
    readiness_approval_map = readiness_contracts.get("sf1b_approval_contracts")
    readiness_approval_map_ok = isinstance(readiness_approval_map, dict)
    if readiness_approval_map is not None and not readiness_approval_map_ok:
        failures.append(
            _failure(
                "READINESS_APPROVAL_CONTRACT_MAP_INVALID",
                "source.contracts.sf1b_approval_contracts",
                "readiness sf1b_approval_contracts must be an object when present",
            )
        )

    source_contracts = source_resolution.get("contracts", {})

    for spec in CONTRACT_SPECS:
        label = spec["label"]
        if label == "reentry_cli":
            readiness_field = "source.reentry_cli_contract"
            readiness_value = readiness_source.get("reentry_cli_contract")
        else:
            readiness_field = f"source.contracts.{spec['readiness_label']}"
            readiness_value = readiness_contracts.get(spec["readiness_label"])

        approval_present = label in approval_contracts
        approval_value = approval_contracts.get(label)
        source_value = source_contracts.get(label)

        approval_valid = isinstance(approval_value, str) and bool(approval_value)
        if not approval_present:
            failures.append(
                _failure(
                    "APPROVAL_CONTRACT_MISSING",
                    label,
                    "approval request is missing this contract label",
                    readiness_field=readiness_field,
                    readiness_value=readiness_value,
                    source_value=source_value,
                )
            )
        elif not approval_valid:
            failures.append(
                _failure(
                    "APPROVAL_CONTRACT_INVALID",
                    label,
                    "approval contract value must be a non-empty string",
                    after=approval_value,
                    readiness_value=readiness_value,
                    source_value=source_value,
                )
            )

        readiness_valid = isinstance(readiness_value, str) and bool(readiness_value)
        if not readiness_valid:
            failures.append(
                _failure(
                    "READINESS_CONTRACT_MISSING",
                    readiness_field,
                    "readiness expected contract value is missing or invalid",
                    approval_label=label,
                    approval_value=approval_value,
                    source_value=source_value,
                )
            )

        source_valid = isinstance(source_value, str) and bool(source_value)
        # Missing source constants are reported by source_resolution; do not
        # duplicate SOURCE_CONTRACT_UNRESOLVED here, but keep a marker.

        expected = source_value if source_valid else (
            readiness_value if readiness_valid else None
        )
        if (
            approval_valid
            and expected is not None
            and approval_value != expected
        ):
            failures.append(
                _failure(
                    "CONTRACT_MISMATCH",
                    label,
                    "approval contract value differs from the expected "
                    "readiness/source contract",
                    before=expected,
                    after=approval_value,
                    approval_field=label,
                    readiness_field=readiness_field,
                    readiness_value=readiness_value,
                    source_value=source_value,
                )
            )

        if (
            readiness_valid
            and source_valid
            and readiness_value != source_value
        ):
            failures.append(
                _failure(
                    "READINESS_SOURCE_CONTRACT_MISMATCH",
                    readiness_field,
                    "readiness expected contract value differs from the "
                    "actual source constant",
                    before=source_value,
                    after=readiness_value,
                    approval_label=label,
                    source_value=source_value,
                    readiness_value=readiness_value,
                )
            )

        # Wave 13 readiness carries a compact sf1b_approval_contracts map and
        # a duplicate sf1b_reentry_cli_contract field; enforce them when
        # present so no second copy can drift.
        if readiness_approval_map_ok:
            map_value = readiness_approval_map.get(label)
            map_expected = source_value if source_valid else readiness_value
            if map_expected is not None and map_value != map_expected:
                failures.append(
                    _failure(
                        "READINESS_APPROVAL_MAP_MISMATCH",
                        f"source.contracts.sf1b_approval_contracts.{label}",
                        "readiness sf1b_approval_contracts value differs from "
                        "the source/expected contract value",
                        before=map_expected,
                        after=map_value,
                        approval_label=label,
                    )
                )
        if label == "reentry_cli":
            duplicate = readiness_contracts.get("sf1b_reentry_cli_contract")
            if duplicate is not None and readiness_valid and duplicate != readiness_value:
                failures.append(
                    _failure(
                        "READINESS_REENTRY_DUPLICATE_MISMATCH",
                        "source.contracts.sf1b_reentry_cli_contract",
                        "readiness duplicate reentry contract differs from "
                        "source.reentry_cli_contract",
                        before=readiness_value,
                        after=duplicate,
                    )
                )

        labels_report[label] = {
            "label": label,
            "approval_present": approval_present,
            "approval_value": approval_value,
            "readiness_field": readiness_field,
            "readiness_value": readiness_value,
            "source_value": source_value,
            "approval_matches_source": (
                approval_valid and source_valid and approval_value == source_value
            ),
            "approval_matches_readiness": (
                approval_valid
                and readiness_valid
                and approval_value == readiness_value
            ),
            "readiness_matches_source": (
                readiness_valid
                and source_valid
                and readiness_value == source_value
            ),
        }

    return {
        "checked": True,
        "ok": not failures,
        "labels": labels_report,
        "failures": failures,
    }


# ---------------------------------------------------------------------------
# Baseline SHA split and manifest helpers
# ---------------------------------------------------------------------------


def _normalize_manifest_path(path: Any) -> str:
    if not isinstance(path, str) or not path.strip():
        raise ManifestError("manifest path column is empty or not a string")
    text = path.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if text.startswith("/") or ".." in text.split("/"):
        raise ManifestError(f"manifest path is not a safe relative path: {path!r}")
    return text


def _manifest_from_json(data: Any) -> dict[str, str]:
    if not isinstance(data, dict):
        raise ManifestError("JSON manifest must be an object")
    files = data.get("files", data)
    if not isinstance(files, dict):
        raise ManifestError("JSON manifest 'files' must be an object")
    entries: dict[str, str] = {}
    for raw_path, info in files.items():
        rel = _normalize_manifest_path(raw_path)
        if isinstance(info, dict):
            digest = info.get("sha256")
        else:
            digest = info
        if not isinstance(digest, str) or not SHA256_RE.match(digest):
            raise ManifestError(
                f"manifest entry {raw_path!r} has invalid sha256 {digest!r}"
            )
        entries[rel] = digest
    return entries


def parse_sha256_manifest(path: str | os.PathLike[str]) -> dict[str, str]:
    """Parse FILE-SHA.tsv (``sha256<TAB>files``) or a JSON hash manifest."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"cannot read manifest {p}: {exc}") from exc
    if p.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ManifestError(f"manifest {p} is not valid JSON: {exc}") from exc
        return _manifest_from_json(data)

    entries: dict[str, str] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "\t" in line:
            first, second = line.split("\t", 1)
        else:
            raise ManifestError(
                f"manifest {p} line {lineno} is not tab-separated: {line!r}"
            )
        first = first.strip()
        second = second.strip()
        if not second:
            raise ManifestError(f"manifest {p} line {lineno} has an empty column")
        tokens = {first.lower(), second.lower()}
        if (
            not SHA256_RE.match(first)
            and ("sha256" in tokens or "files" in tokens or "path" in tokens)
        ):
            # Header line such as ``sha256<TAB>files``.
            continue
        if SHA256_RE.match(first):
            digest = first
            raw_path = second
        elif SHA256_RE.match(second):
            digest = second
            raw_path = first
        else:
            raise ManifestError(
                f"manifest {p} line {lineno} has no full 64-hex sha256 column: "
                f"{line!r}"
            )
        rel = _normalize_manifest_path(raw_path)
        if rel in entries and entries[rel] != digest:
            raise ManifestError(
                f"manifest {p} has conflicting duplicate entries for {rel!r}"
            )
        entries[rel] = digest
    if not entries:
        raise ManifestError(f"manifest {p} contains no entries")
    return entries


def verify_baseline_sha_split(
    *,
    baseline_json_path: str | os.PathLike[str],
    file_sha_manifest_path: str | os.PathLike[str],
    approval_request: dict[str, Any] | None = None,
    source_pins: dict[str, Any] | None = None,
    extra_payloads: Sequence[tuple[str, Any]] = (),
    manifest_root: str | os.PathLike[str] | None = None,
    verify_manifest_entries: bool = False,
) -> dict[str, Any]:
    """Verify the split baseline SHA fields and reject the old ambiguous key."""
    failures: list[dict[str, Any]] = []
    baseline_path = Path(baseline_json_path)
    manifest_path = Path(file_sha_manifest_path)
    actual = {
        "baseline_json_sha256": sha256_file(baseline_path),
        "baseline_file_manifest_sha256": sha256_file(manifest_path),
    }
    split_keys = (
        ("baseline_json_sha256", baseline_path),
        ("baseline_file_manifest_sha256", manifest_path),
    )

    payloads: list[tuple[str, Any, bool]] = []
    if approval_request is not None:
        payloads.append(("approval_request", approval_request, True))
    if source_pins is not None:
        payloads.append(("source_pins", source_pins, True))
    for name, payload in extra_payloads:
        payloads.append((name, payload, False))

    ambiguous: list[dict[str, Any]] = []
    declared: dict[str, Any] = {}
    for name, payload, required in payloads:
        for json_path, value in _walk_key_paths(
            payload, "baseline_manifest_sha256"
        ):
            entry = {"payload": name, "field": f"{name}.{json_path}", "after": value}
            ambiguous.append(entry)
            failures.append(
                _failure(
                    "AMBIGUOUS_BASELINE_SHA_KEY",
                    f"{name}.{json_path}",
                    "old ambiguous key baseline_manifest_sha256 must not be "
                    "used; use baseline_json_sha256 and "
                    "baseline_file_manifest_sha256",
                    payload=name,
                    after=value,
                )
            )
        payload_declared: dict[str, Any] = {}
        for key, _path in split_keys:
            present = isinstance(payload, dict) and key in payload
            value = payload.get(key) if isinstance(payload, dict) else None
            if present:
                payload_declared[key] = value
            if present or required:
                if not present:
                    failures.append(
                        _failure(
                            "BASELINE_SPLIT_KEY_MISSING",
                            f"{name}.{key}",
                            "required split baseline SHA field is missing",
                            payload=name,
                            before=actual[key],
                        )
                    )
                    continue
                if not isinstance(value, str) or not value:
                    failures.append(
                        _failure(
                            "BASELINE_SPLIT_KEY_INVALID",
                            f"{name}.{key}",
                            "split baseline SHA field must be a non-empty string",
                            payload=name,
                            before=actual[key],
                            after=value,
                        )
                    )
                    continue
                if len(value) != HEX64 or not SHA256_RE.match(value):
                    failures.append(
                        _failure(
                            "BASELINE_SHA_FORMAT_INVALID",
                            f"{name}.{key}",
                            "baseline SHA must be a full 64-character lowercase "
                            "hex sha256 digest",
                            payload=name,
                            before=actual[key],
                            after=value,
                        )
                    )
                    continue
                if value != actual[key]:
                    failures.append(
                        _failure(
                            "BASELINE_SHA_MISMATCH",
                            f"{name}.{key}",
                            "declared baseline SHA does not match the actual "
                            "baseline file",
                            payload=name,
                            before=actual[key],
                            after=value,
                            file=str((baseline_path if key == "baseline_json_sha256" else manifest_path)),
                        )
                    )
        if payload_declared:
            declared[name] = payload_declared

    manifest_entries: dict[str, str] = {}
    manifest_error: str | None = None
    try:
        manifest_entries = parse_sha256_manifest(manifest_path)
    except ManifestError as exc:
        manifest_error = str(exc)
        failures.append(
            _failure(
                "FILE_SHA_MANIFEST_INVALID",
                "FILE-SHA.tsv",
                str(exc),
                path=str(manifest_path),
            )
        )

    manifest_verified_count = 0
    manifest_integrity: dict[str, Any] = {
        "checked": False,
        "ok": True,
        "entries": len(manifest_entries),
        "verified": 0,
        "failures": [],
    }
    if manifest_entries:
        manifest_integrity["checked"] = bool(
            verify_manifest_entries or manifest_root is not None
        )
        if verify_manifest_entries and manifest_root is None:
            failures.append(
                _failure(
                    "MANIFEST_ROOT_REQUIRED",
                    "manifest_root",
                    "--manifest-root is required to verify manifest entries",
                )
            )
            manifest_integrity["ok"] = False
        elif manifest_root is not None:
            root = Path(manifest_root).resolve()
            for rel, expected_sha in sorted(manifest_entries.items()):
                try:
                    target = root / rel
                    resolved = target.resolve()
                    resolved.relative_to(root)
                except (OSError, ValueError):
                    failures.append(
                        _failure(
                            "MANIFEST_ENTRY_PATH_UNSAFE",
                            rel,
                            "manifest entry escapes manifest_root",
                            path=str(target),
                        )
                    )
                    continue
                if not target.is_file():
                    failures.append(
                        _failure(
                            "MANIFEST_ENTRY_MISSING",
                            rel,
                            "manifest entry file does not exist",
                            path=str(target),
                            before=expected_sha,
                        )
                    )
                    continue
                actual_sha = sha256_file(target)
                if actual_sha != expected_sha:
                    failures.append(
                        _failure(
                            "MANIFEST_ENTRY_SHA_MISMATCH",
                            rel,
                            "manifest entry file hash differs from FILE-SHA.tsv",
                            path=str(target),
                            before=expected_sha,
                            after=actual_sha,
                        )
                    )
                else:
                    manifest_verified_count += 1
            manifest_integrity["verified"] = manifest_verified_count
            manifest_integrity["root"] = str(root)
            manifest_integrity["ok"] = not any(
                failure["code"].startswith("MANIFEST_")
                or failure["code"].startswith("FILE_SHA_")
                for failure in failures
            )

    return {
        "checked": True,
        "ok": not failures,
        "failures": failures,
        "actual_sha256": actual,
        "declared_sha256": declared,
        "ambiguous_keys": ambiguous,
        "manifest_entries": len(manifest_entries),
        "manifest_error": manifest_error,
        "manifest_integrity": manifest_integrity,
        "baseline_path": str(baseline_path.resolve()),
        "file_sha_manifest_path": str(manifest_path.resolve()),
    }


# ---------------------------------------------------------------------------
# Evidence write guard (never writes)
# ---------------------------------------------------------------------------


def _manifest_lookup(
    entries: Mapping[str, str],
    target: Path,
    *,
    manifest_path: Path | None,
    manifest_root: str | os.PathLike[str] | None,
) -> tuple[str | None, str | None, bool]:
    """Return (expected_sha, manifest_key, ambiguous)."""
    target_resolved = target.resolve()
    roots: list[Path] = []
    if manifest_root is not None:
        roots.append(Path(manifest_root).resolve())
    if manifest_path is not None:
        roots.extend(
            [
                manifest_path.resolve().parent,
                manifest_path.resolve().parent.parent,
            ]
        )
    roots.append(Path.cwd().resolve())

    for root in roots:
        try:
            rel = target_resolved.relative_to(root).as_posix()
        except ValueError:
            continue
        if rel in entries:
            return entries[rel], rel, False

    direct = target_resolved.as_posix()
    if direct in entries:
        return entries[direct], direct, False

    suffix_matches = [
        (key, digest)
        for key, digest in entries.items()
        if direct.endswith("/" + key)
    ]
    if len(suffix_matches) == 1:
        key, digest = suffix_matches[0]
        return digest, key, False
    if len(suffix_matches) > 1:
        return None, None, True
    return None, None, False


def guard_evidence_write(
    *,
    target: str | os.PathLike[str],
    content: str | bytes | None = None,
    content_file: str | os.PathLike[str] | None = None,
    expected_sha256: str | None = None,
    manifest: str | os.PathLike[str] | None = None,
    manifest_root: str | os.PathLike[str] | None = None,
    allow_new: bool = True,
) -> dict[str, Any]:
    """Check a proposed evidence write without writing anything.

    Existing target:
      * differing proposed bytes -> REFUSE (OVERWRITE_DIFFERENT_BYTES);
      * existing bytes disagreeing with expected/manifest hash -> REFUSE;
      * identical bytes (or an identical expected hash) -> ALLOW idempotently.
    Missing target: ALLOW new by default, but proposed bytes must match any
    supplied expected/manifest hash.  The function never opens the target for
    writing.
    """
    target_path = Path(target)
    result: dict[str, Any] = {
        "contract": GUARD_CONTRACT,
        "ok": False,
        "status": "REFUSE",
        "action": "refuse",
        "code": None,
        "detail": None,
        "target": str(target_path.resolve()),
        "existing": target_path.exists(),
        "existing_sha256": None,
        "proposed_sha256": None,
        "expected_sha256": expected_sha256,
        "manifest": str(Path(manifest).resolve()) if manifest is not None else None,
        "manifest_key": None,
        "manifest_sha256": None,
        "manifest_entry_found": False,
        "write_attempted": False,
        "wrote": False,
    }

    def refuse(code: str, detail: str) -> dict[str, Any]:
        result["code"] = code
        result["detail"] = detail
        result["ok"] = False
        result["status"] = "REFUSE"
        result["action"] = "refuse"
        return result

    if expected_sha256 is not None:
        if not isinstance(expected_sha256, str) or len(expected_sha256) != HEX64 or not SHA256_RE.match(expected_sha256):
            return refuse(
                "INVALID_EXPECTED_SHA256",
                "expected_sha256 must be a full 64-character lowercase hex digest",
            )

    proposed_bytes: bytes | None = None
    if content is not None and content_file is not None:
        return refuse(
            "INVALID_INPUT",
            "pass content or content_file, not both",
        )
    if content_file is not None:
        try:
            proposed_bytes = Path(content_file).read_bytes()
        except OSError as exc:
            raise AuditInputError(
                f"cannot read content file {content_file}: {exc}"
            ) from exc
    elif content is not None:
        if isinstance(content, str):
            proposed_bytes = content.encode("utf-8")
        elif isinstance(content, (bytes, bytearray)):
            proposed_bytes = bytes(content)
        else:
            return refuse("INVALID_INPUT", "content must be str or bytes")
    if proposed_bytes is not None:
        result["proposed_sha256"] = sha256_bytes(proposed_bytes)

    manifest_entries: dict[str, str] = {}
    manifest_hash: str | None = None
    if manifest is not None:
        try:
            manifest_entries = parse_sha256_manifest(manifest)
        except ManifestError as exc:
            return refuse("MANIFEST_INVALID", str(exc))
        manifest_hash, manifest_key, ambiguous = _manifest_lookup(
            manifest_entries,
            target_path,
            manifest_path=Path(manifest),
            manifest_root=manifest_root,
        )
        if ambiguous:
            return refuse(
                "MANIFEST_AMBIGUOUS_MATCH",
                "target matches multiple manifest entries; pass --manifest-root",
            )
        if manifest_key is not None:
            result["manifest_key"] = manifest_key
            result["manifest_sha256"] = manifest_hash
            result["manifest_entry_found"] = True

    def check_proposed_hashes() -> dict[str, Any] | None:
        if proposed_bytes is None:
            return None
        proposed_sha = result["proposed_sha256"]
        if expected_sha256 is not None and proposed_sha != expected_sha256:
            return refuse(
                "PROPOSED_HASH_MISMATCH",
                "proposed content hash differs from expected_sha256",
            )
        if manifest_hash is not None and proposed_sha != manifest_hash:
            return refuse(
                "PROPOSED_HASH_MISMATCH",
                "proposed content hash differs from the evidence manifest hash",
            )
        return None

    if target_path.exists():
        if not target_path.is_file():
            return refuse(
                "TARGET_NOT_REGULAR_FILE",
                "existing target is not a regular file",
            )
        try:
            existing_bytes = target_path.read_bytes()
        except OSError as exc:
            raise AuditInputError(
                f"cannot read existing target {target_path}: {exc}"
            ) from exc
        existing_sha = sha256_bytes(existing_bytes)
        result["existing_sha256"] = existing_sha

        if proposed_bytes is not None and proposed_bytes != existing_bytes:
            return refuse(
                "OVERWRITE_DIFFERENT_BYTES",
                "existing evidence bytes differ from the proposed bytes; "
                "overwriting existing evidence is refused",
            )
        if expected_sha256 is not None and existing_sha != expected_sha256:
            return refuse(
                "EXISTING_TARGET_HASH_MISMATCH",
                "existing target hash differs from expected_sha256",
            )
        if manifest_hash is not None and existing_sha != manifest_hash:
            return refuse(
                "EVIDENCE_MANIFEST_MISMATCH",
                "existing target hash differs from the evidence manifest hash",
            )
        if proposed_bytes is not None:
            mismatch = check_proposed_hashes()
            if mismatch is not None:
                return mismatch
            result.update(
                {
                    "ok": True,
                    "status": "ALLOW",
                    "action": "allow_identical",
                    "code": None,
                    "detail": "existing evidence is byte-identical; rewrite "
                    "is idempotent and no write is performed",
                }
            )
            return result
        if expected_sha256 is not None or manifest_hash is not None:
            result.update(
                {
                    "ok": True,
                    "status": "ALLOW",
                    "action": "allow_identical",
                    "code": None,
                    "detail": "existing target matches the expected/manifest "
                    "hash; rewrite is idempotent and no write is performed",
                }
            )
            return result
        return refuse(
            "EXISTING_TARGET_UNVERIFIED",
            "existing target has no supplied proposed content/hash to prove "
            "the rewrite would be identical; refusing overwrite",
        )

    # New target.
    if not allow_new:
        return refuse(
            "NEW_TARGET_DISALLOWED",
            "target does not exist and allow_new is false",
        )
    if proposed_bytes is not None:
        mismatch = check_proposed_hashes()
        if mismatch is not None:
            return mismatch
    if (
        proposed_bytes is None
        and expected_sha256 is not None
        and manifest_hash is not None
        and expected_sha256 != manifest_hash
    ):
        return refuse(
            "HASH_CONFLICT",
            "expected_sha256 and the evidence manifest hash disagree",
        )
    result.update(
        {
            "ok": True,
            "status": "ALLOW",
            "action": "allow_new",
            "code": None,
            "detail": "target does not exist; new evidence write is allowed",
        }
    )
    return result


# ---------------------------------------------------------------------------
# Ownership-aware change-scope audit
# ---------------------------------------------------------------------------


def _safe_relative(path: Any, *, allow_dot: bool = False) -> str | None:
    if not isinstance(path, str) or not path:
        return None
    text = path.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if not text:
        return "." if allow_dot else None
    if text == ".":
        return "." if allow_dot else None
    if text.startswith("/"):
        return None
    parts = text.split("/")
    if ".." in parts:
        return None
    clean = [part for part in parts if part and part != "."]
    if not clean:
        return "." if allow_dot else None
    return "/".join(clean)


def _normalize_ownership(
    ownership: Any,
) -> tuple[dict[str, list[str]], list[dict[str, Any]]]:
    failures: list[dict[str, Any]] = []
    roles: dict[str, list[str]] = {}
    if ownership is None:
        return roles, failures
    if isinstance(ownership, Mapping):
        items: list[tuple[Any, Any]] = list(ownership.items())
    elif isinstance(ownership, (list, tuple, set)):
        items = [("unassigned", list(ownership))]
    else:
        return {}, [
            _failure(
                "SCOPE_ALLOWLIST_INVALID",
                "ownership",
                "ownership allowlist must be a role->paths mapping or a list "
                "of paths",
            )
        ]
    for role, raw_patterns in items:
        if not isinstance(role, str) or not role:
            failures.append(
                _failure(
                    "SCOPE_ALLOWLIST_INVALID",
                    str(role),
                    "ownership role must be a non-empty string",
                )
            )
            continue
        if isinstance(raw_patterns, str):
            patterns = [raw_patterns]
        elif isinstance(raw_patterns, (list, tuple, set)):
            patterns = list(raw_patterns)
        else:
            failures.append(
                _failure(
                    "SCOPE_ALLOWLIST_INVALID",
                    role,
                    "ownership role entry must be a path or list of paths",
                )
            )
            continue
        cleaned: list[str] = []
        for pattern in patterns:
            if not isinstance(pattern, str) or not pattern:
                failures.append(
                    _failure(
                        "SCOPE_ALLOWLIST_INVALID",
                        role,
                        "ownership path pattern must be a non-empty string",
                    )
                )
                continue
            text = pattern.replace("\\", "/")
            while text.startswith("./"):
                text = text[2:]
            if text.startswith("/") or ".." in text.split("/"):
                failures.append(
                    _failure(
                        "SCOPE_ALLOWLIST_INVALID",
                        role,
                        f"ownership path pattern escapes the audited root: {pattern!r}",
                    )
                )
                continue
            cleaned.append(text)
        roles[role] = sorted(set(cleaned))
    return roles, failures


def _pattern_matches(rel: str, pattern: str) -> bool:
    if pattern.endswith("/"):
        return rel.startswith(pattern)
    if rel == pattern:
        return True
    return fnmatch.fnmatchcase(rel, pattern)


def audit_change_scope(
    *,
    baseline_json: str | os.PathLike[str] | dict[str, Any],
    current_root: str | os.PathLike[str],
    baseline_source_root: str | os.PathLike[str] | None = None,
    scopes: Sequence[str] | None = None,
    ownership: Mapping[str, Sequence[str]] | Sequence[str] | None = None,
    file_sha_manifest: str | os.PathLike[str] | None = None,
    manifest_root: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Compare a baseline SHA manifest to current files and enforce ownership.

    No files are modified and no symlinked directory is followed.  Every
    changed, added or deleted path under the requested scopes must be matched
    by a role allowlist pattern; unmatched paths are FAIL failures.
    """
    failures: list[dict[str, Any]] = []
    baseline_path: Path | None = None
    if isinstance(baseline_json, (str, os.PathLike)):
        baseline_path = Path(baseline_json)
        baseline_data = _load_json_file(baseline_path, "baseline json")
    elif isinstance(baseline_json, dict):
        baseline_data = baseline_json
    else:
        raise AuditInputError("baseline_json must be a path or object")

    files = baseline_data.get("files") if isinstance(baseline_data, dict) else None
    if not isinstance(files, dict) or not files:
        failures.append(
            _failure(
                "BASELINE_MANIFEST_INVALID",
                "files",
                "baseline JSON must contain a non-empty 'files' mapping",
            )
        )
        return {
            "checked": True,
            "ok": False,
            "failures": failures,
            "baseline_manifest": str(baseline_path.resolve()) if baseline_path else None,
            "current_root": str(Path(current_root).resolve()),
            "scopes": [],
            "changes": {"changed": [], "added": [], "deleted": []},
            "allowed_changes": [],
            "unexpected_changes": [],
            "by_role": {},
        }

    baseline_entries: dict[str, str] = {}
    for raw_rel, info in files.items():
        rel = _safe_relative(raw_rel)
        if rel is None:
            failures.append(
                _failure(
                    "BASELINE_MANIFEST_INVALID",
                    str(raw_rel),
                    "baseline file path is not a safe relative path",
                )
            )
            continue
        if isinstance(info, dict):
            digest = info.get("sha256")
        elif isinstance(info, str):
            digest = info
        else:
            digest = None
        if not isinstance(digest, str) or len(digest) != HEX64 or not SHA256_RE.match(digest):
            failures.append(
                _failure(
                    "BASELINE_MANIFEST_INVALID",
                    rel,
                    "baseline file entry must carry a full 64-character "
                    "lowercase hex sha256",
                    after=digest,
                )
            )
            continue
        baseline_entries[rel] = digest
    if failures:
        return {
            "checked": True,
            "ok": False,
            "failures": failures,
            "baseline_manifest": str(baseline_path.resolve()) if baseline_path else None,
            "current_root": str(Path(current_root).resolve()),
            "scopes": [],
            "changes": {"changed": [], "added": [], "deleted": []},
            "allowed_changes": [],
            "unexpected_changes": [],
            "by_role": {},
        }

    root = Path(current_root).resolve()
    if not root.is_dir():
        raise AuditInputError(f"current root is not a directory: {current_root}")

    # 1. Baseline snapshot integrity (source tree copy vs baseline manifest).
    baseline_integrity: dict[str, Any] = {
        "checked": False,
        "ok": True,
        "root": None,
        "failures": [],
    }
    bsr: Path | None = None
    if baseline_source_root is not None:
        bsr = Path(baseline_source_root).resolve()
        if not bsr.is_dir():
            failures.append(
                _failure(
                    "BASELINE_SOURCE_ROOT_MISSING",
                    "baseline_source_root",
                    "baseline source tree copy directory does not exist",
                    path=str(bsr),
                )
            )
            bsr = None
    elif baseline_path is not None:
        candidate = baseline_path.resolve().parent / "source"
        if candidate.is_dir():
            bsr = candidate
    if bsr is not None:
        baseline_integrity["checked"] = True
        baseline_integrity["root"] = str(bsr)
        integrity_failures: list[dict[str, Any]] = []
        for rel, expected_sha in sorted(baseline_entries.items()):
            p = bsr / rel
            if not p.is_file():
                integrity_failures.append(
                    _failure(
                        "BASELINE_SNAPSHOT_FILE_MISSING",
                        rel,
                        "baseline source tree copy is missing a manifest file",
                        path=str(p),
                        before=expected_sha,
                    )
                )
                continue
            actual_sha = sha256_file(p)
            if actual_sha != expected_sha:
                integrity_failures.append(
                    _failure(
                        "BASELINE_SNAPSHOT_FILE_MISMATCH",
                        rel,
                        "baseline source tree copy does not match baseline.json",
                        path=str(p),
                        before=expected_sha,
                        after=actual_sha,
                    )
                )
        baseline_integrity["failures"] = integrity_failures
        baseline_integrity["ok"] = not integrity_failures
        failures.extend(integrity_failures)

    # 2. Optional FILE-SHA.tsv verification (separate manifest of the snapshot).
    manifest_integrity: dict[str, Any] = {
        "checked": False,
        "ok": True,
        "entries": 0,
        "verified": 0,
        "failures": [],
    }
    if file_sha_manifest is not None:
        try:
            manifest_entries = parse_sha256_manifest(file_sha_manifest)
        except ManifestError as exc:
            manifest_failures = [
                _failure(
                    "FILE_SHA_MANIFEST_INVALID",
                    "FILE-SHA.tsv",
                    str(exc),
                    path=str(Path(file_sha_manifest).resolve()),
                )
            ]
        else:
            manifest_integrity["entries"] = len(manifest_entries)
            if manifest_root is not None:
                manifest_integrity["checked"] = True
                mroot = Path(manifest_root).resolve()
                manifest_integrity["root"] = str(mroot)
                manifest_failures = []
                for rel, expected_sha in sorted(manifest_entries.items()):
                    try:
                        target = mroot / rel
                        target.resolve().relative_to(mroot)
                    except (OSError, ValueError):
                        manifest_failures.append(
                            _failure(
                                "MANIFEST_ENTRY_PATH_UNSAFE",
                                rel,
                                "manifest entry escapes manifest_root",
                                path=str(target),
                            )
                        )
                        continue
                    if not target.is_file():
                        manifest_failures.append(
                            _failure(
                                "MANIFEST_ENTRY_MISSING",
                                rel,
                                "manifest entry file does not exist",
                                path=str(target),
                                before=expected_sha,
                            )
                        )
                        continue
                    actual_sha = sha256_file(target)
                    if actual_sha != expected_sha:
                        manifest_failures.append(
                            _failure(
                                "MANIFEST_ENTRY_SHA_MISMATCH",
                                rel,
                                "manifest entry file hash differs from FILE-SHA.tsv",
                                path=str(target),
                                before=expected_sha,
                                after=actual_sha,
                            )
                        )
                    else:
                        manifest_integrity["verified"] += 1
            else:
                manifest_failures = []
        manifest_integrity["failures"] = manifest_failures
        manifest_integrity["ok"] = not manifest_failures
        failures.extend(manifest_failures)

    # 3. Current files vs baseline manifest.
    changed: list[str] = []
    deleted: list[str] = []
    unchanged = 0
    current_hashes: dict[str, str] = {}
    for rel, expected_sha in sorted(baseline_entries.items()):
        p = root / rel
        if not p.exists():
            deleted.append(rel)
            continue
        if not p.is_file():
            failures.append(
                _failure(
                    "SCOPE_CURRENT_PATH_NOT_FILE",
                    rel,
                    "current path exists but is not a regular file",
                    path=str(p),
                )
            )
            changed.append(rel)
            continue
        actual_sha = sha256_file(p)
        current_hashes[rel] = actual_sha
        if actual_sha != expected_sha:
            changed.append(rel)
        else:
            unchanged += 1

    # 4. Added files under scopes.  A directory scope assumes the baseline
    # manifest enumerates every pre-existing file in that directory; for a
    # partial baseline manifest pass explicit paths of proposed new files as
    # scopes instead.  With no scopes, added-file detection is not attempted.
    added_scan = scopes is not None
    scope_list: list[str] = []
    added: set[str] = set()
    for raw_scope in scopes or ():
        scope = _safe_relative(raw_scope, allow_dot=True)
        if scope is None:
            failures.append(
                _failure(
                    "SCOPE_INVALID_PATH",
                    str(raw_scope),
                    "scope path must be relative and must not escape current_root",
                )
            )
            continue
        if scope not in scope_list:
            scope_list.append(scope)
        target = root if scope == "." else root / scope
        if target.is_file():
            rel = target.relative_to(root).as_posix()
            if rel not in baseline_entries:
                added.add(rel)
            continue
        if not target.is_dir():
            failures.append(
                _failure(
                    "SCOPE_PATH_MISSING",
                    scope,
                    "audited scope does not exist in current_root",
                    path=str(target),
                )
            )
            continue
        for dirpath, dirnames, filenames in os.walk(target, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if d not in PRUNE_DIRS)
            for filename in sorted(filenames):
                full = Path(dirpath) / filename
                rel = full.relative_to(root).as_posix()
                if rel not in baseline_entries:
                    added.add(rel)

    added_list = sorted(added)

    # 5. Ownership allowlist: report allowed vs unexpected changes.
    roles, ownership_failures = _normalize_ownership(ownership)
    failures.extend(ownership_failures)
    all_changes: list[tuple[str, str]] = (
        [(p, "changed") for p in changed]
        + [(p, "added") for p in added_list]
        + [(p, "deleted") for p in deleted]
    )
    allowed_changes: list[dict[str, Any]] = []
    unexpected_changes: list[dict[str, Any]] = []
    for path, kind in sorted(all_changes, key=lambda item: (item[1], item[0])):
        matched_roles = [
            role
            for role, patterns in roles.items()
            if any(_pattern_matches(path, pattern) for pattern in patterns)
        ]
        if matched_roles:
            allowed_changes.append({"path": path, "kind": kind, "roles": matched_roles})
        else:
            unexpected_changes.append({"path": path, "kind": kind})
            extra: dict[str, Any] = {"kind": kind}
            if kind == "changed":
                extra["before"] = baseline_entries.get(path)
                extra["after"] = current_hashes.get(path)
            elif kind == "deleted":
                extra["before"] = baseline_entries.get(path)
            failures.append(
                _failure(
                    "SCOPE_UNEXPECTED_CHANGE",
                    path,
                    f"unexpected {kind} path under audited scope",
                    **extra,
                )
            )

    by_role: dict[str, list[dict[str, str]]] = {role: [] for role in roles}
    for item in allowed_changes:
        for role in item["roles"]:
            by_role.setdefault(role, []).append(
                {"path": item["path"], "kind": item["kind"]}
            )

    return {
        "checked": True,
        "ok": not failures,
        "failures": failures,
        "baseline_manifest": str(baseline_path.resolve()) if baseline_path else None,
        "current_root": str(root),
        "baseline_source_root": str(bsr) if bsr is not None else None,
        "manifest_integrity": manifest_integrity,
        "baseline_integrity": baseline_integrity,
        "scopes": scope_list,
        "added_detection": {
            "checked": added_scan,
            "scopes": scope_list,
            "note": (
                "directory scopes require a complete baseline file manifest; "
                "with a partial manifest pass explicit proposed new-file paths"
            ),
        },
        "counts": {
            "baseline": len(baseline_entries),
            "unchanged": unchanged,
            "changed": len(changed),
            "added": len(added_list),
            "deleted": len(deleted),
            "allowed": len(allowed_changes),
            "unexpected": len(unexpected_changes),
        },
        "changes": {
            "changed": changed,
            "added": added_list,
            "deleted": deleted,
        },
        "allowed_changes": allowed_changes,
        "unexpected_changes": unexpected_changes,
        "by_role": by_role,
        "ownership_roles": sorted(roles),
    }


# ---------------------------------------------------------------------------
# Readiness source hash verification and tool policy self-check
# ---------------------------------------------------------------------------


def verify_readiness_source_hashes(
    readiness: dict[str, Any],
    source_root: str | os.PathLike[str] | None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "checked": False,
        "ok": True,
        "failures": [],
        "entries": 0,
        "reason": None,
    }
    if source_root is None:
        result["reason"] = "no source root supplied; source hash verification skipped"
        return result
    source = readiness.get("source") if isinstance(readiness, dict) else None
    hashes = source.get("source_sha256") if isinstance(source, dict) else None
    if hashes is None:
        result["reason"] = "readiness source.source_sha256 is not present"
        return result
    if not isinstance(hashes, dict):
        result["failures"].append(
            _failure(
                "READINESS_SOURCE_HASHES_INVALID",
                "source.source_sha256",
                "readiness source.source_sha256 must be an object",
            )
        )
        result["ok"] = False
        result["checked"] = True
        return result
    root = Path(source_root).resolve()
    result["checked"] = True
    result["source_root"] = str(root)
    result["entries"] = len(hashes)
    failures: list[dict[str, Any]] = []
    for rel, expected in sorted(hashes.items()):
        safe_rel = _safe_relative(rel)
        if safe_rel is None:
            failures.append(
                _failure(
                    "READINESS_SOURCE_HASH_FIELD_INVALID",
                    str(rel),
                    "readiness source hash key is not a safe relative path",
                )
            )
            continue
        if not isinstance(expected, str) or len(expected) != HEX64 or not SHA256_RE.match(expected):
            failures.append(
                _failure(
                    "READINESS_SOURCE_HASH_FORMAT_INVALID",
                    rel,
                    "readiness source hash must be a full 64-character "
                    "lowercase hex sha256",
                    after=expected,
                )
            )
            continue
        p = root / safe_rel
        if not p.is_file():
            failures.append(
                _failure(
                    "READINESS_SOURCE_FILE_MISSING",
                    rel,
                    "readiness claims a source hash but the file is missing "
                    "under source_root",
                    path=str(p),
                    before=expected,
                )
            )
            continue
        actual = sha256_file(p)
        if actual != expected:
            failures.append(
                _failure(
                    "READINESS_SOURCE_HASH_MISMATCH",
                    rel,
                    "readiness source hash differs from the file under source_root",
                    path=str(p),
                    before=expected,
                    after=actual,
                )
            )
    result["failures"] = failures
    result["ok"] = not failures
    return result


def check_tool_execution_policy(tool_path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    path = Path(tool_path or __file__).resolve()
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        return {
            "ok": False,
            "path": str(path),
            "imports": [],
            "unexpected_imports": [],
            "error": f"{type(exc).__name__}: {exc}",
        }
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
    unexpected = sorted(imports - ALLOWED_TOOL_IMPORTS)
    allowed_ok = not unexpected
    # Explicitly confirm no product module string is imported or executed by
    # the tool.  (The literal names below are only audit data, never imports.)
    forbidden_import_roots = {"betelgeuze_engine_v2", "rdkit", "torch", "numpy"}
    product_imports = sorted(imports & forbidden_import_roots)
    return {
        "ok": allowed_ok and not product_imports,
        "path": str(path),
        "imports": sorted(imports),
        "unexpected_imports": unexpected,
        "product_imports": product_imports,
        "stdlib_only": allowed_ok and not product_imports,
    }


# ---------------------------------------------------------------------------
# Main audit orchestration
# ---------------------------------------------------------------------------


def run_audit(
    *,
    approval_request: str | os.PathLike[str] | dict[str, Any] | None = None,
    approval_json: dict[str, Any] | str | None = None,
    readiness: str | os.PathLike[str] | dict[str, Any],
    source_root: str | os.PathLike[str] | None = None,
    source_files: Sequence[str | os.PathLike[str]] | str | os.PathLike[str] | None = None,
    baseline_json: str | os.PathLike[str],
    file_sha_manifest: str | os.PathLike[str],
    source_pins: str | os.PathLike[str] | dict[str, Any] | None = None,
    mutation: dict[str, Any] | str | None = None,
    manifest_root: str | os.PathLike[str] | None = None,
    verify_manifest_entries: bool = False,
    scope_root: str | os.PathLike[str] | None = None,
    scope_allowlist: Mapping[str, Sequence[str]] | Sequence[str] | None = None,
    scope_paths: Sequence[str] | str | None = None,
    baseline_source_root: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Run all requested checks and return a JSON-serialisable report.

    The real evidence files are only read.  Any mutation is applied to an
    in-memory copy; read-only verification re-hashes path inputs at the end.
    """
    if approval_json is not None and approval_request is not None:
        raise AuditInputError(
            "pass either approval_request (path/object) or approval_json "
            "(inline JSON string), not both"
        )
    inputs: list[dict[str, Any]] = []
    path_inputs: list[tuple[str, Path]] = []

    if approval_json is not None:
        approval, approval_meta = _coerce_mapping_payload(
            approval_json, "approval_json", allow_inline_json=True
        )
    elif approval_request is not None:
        if isinstance(approval_request, str) and approval_request.lstrip().startswith("{"):
            approval, approval_meta = _coerce_mapping_payload(
                approval_request, "approval_request", allow_inline_json=True
            )
        else:
            approval, approval_meta = _coerce_mapping_payload(
                approval_request, "approval_request"
            )
    else:
        raise AuditInputError(
            "an approval request is required (path, object or --approval-json)"
        )
    inputs.append(approval_meta)
    if approval_meta.get("path"):
        path_inputs.append(("approval_request", Path(approval_meta["path"])))

    readiness_payload, readiness_meta = _coerce_mapping_payload(
        readiness, "readiness"
    )
    inputs.append(readiness_meta)
    if readiness_meta.get("path"):
        path_inputs.append(("readiness", Path(readiness_meta["path"])))

    baseline_path = Path(baseline_json)
    baseline_meta = {
        "name": "baseline_json",
        "path": str(baseline_path.resolve()),
        "sha256": sha256_file(baseline_path),
    }
    inputs.append(baseline_meta)
    path_inputs.append(("baseline_json", baseline_path))

    manifest_path = Path(file_sha_manifest)
    manifest_meta = {
        "name": "file_sha_manifest",
        "path": str(manifest_path.resolve()),
        "sha256": sha256_file(manifest_path),
    }
    inputs.append(manifest_meta)
    path_inputs.append(("file_sha_manifest", manifest_path))

    source_pins_payload: dict[str, Any] | None = None
    if source_pins is not None:
        source_pins_payload, source_pins_meta = _coerce_mapping_payload(
            source_pins, "source_pins"
        )
        inputs.append(source_pins_meta)
        if source_pins_meta.get("path"):
            path_inputs.append(("source_pins", Path(source_pins_meta["path"])))

    if isinstance(source_files, (str, os.PathLike)):
        source_file_list = [source_files]
    else:
        source_file_list = list(source_files or [])
    if source_root is not None and not Path(source_root).is_dir():
        raise AuditInputError(f"source root is not a directory: {source_root}")
    for raw_path in source_file_list:
        p = Path(raw_path)
        if not p.is_file():
            raise AuditInputError(f"source file does not exist: {p}")
        meta = {
            "name": "source_file",
            "path": str(p.resolve()),
            "sha256": sha256_file(p),
        }
        inputs.append(meta)
        path_inputs.append(("source_file", p.resolve()))

    if scope_paths is not None and isinstance(scope_paths, str):
        scope_paths = [scope_paths]

    # Apply optional in-memory tamper/mutation spec.
    mutated_approval, mutated_readiness, mutations_applied = apply_mutation(
        approval, readiness_payload, mutation
    )

    # 1. Static source contracts + 3-way contract audit.
    source_resolution = resolve_source_contracts(
        source_root=source_root, source_files=source_file_list
    )
    contract_audit = audit_contracts(
        mutated_approval, mutated_readiness, source_resolution
    )
    contracts_report = {
        "checked": True,
        "ok": not (source_resolution["failures"] or contract_audit["failures"]),
        "failures": source_resolution["failures"] + contract_audit["failures"],
        "labels": contract_audit["labels"],
        "source_resolution": source_resolution,
    }

    # 2. Readiness source hashes (only when a source root is supplied).
    readiness_hash_report = verify_readiness_source_hashes(
        mutated_readiness, source_root
    )

    # 3. Baseline SHA split + ambiguous key detection.
    baseline_report = verify_baseline_sha_split(
        baseline_json_path=baseline_path,
        file_sha_manifest_path=manifest_path,
        approval_request=mutated_approval,
        source_pins=source_pins_payload,
        extra_payloads=[("readiness", mutated_readiness)],
        manifest_root=manifest_root,
        verify_manifest_entries=verify_manifest_entries,
    )

    # 4. Scope audit (required to be ownership-aware when requested).
    if scope_root is not None:
        scope_report = audit_change_scope(
            baseline_json=baseline_path,
            current_root=scope_root,
            baseline_source_root=baseline_source_root,
            scopes=scope_paths,
            ownership=scope_allowlist,
            file_sha_manifest=manifest_path,
            manifest_root=manifest_root,
        )
    else:
        scope_report = {
            "checked": False,
            "ok": True,
            "failures": [],
            "reason": "scope audit not requested",
        }

    # 5. Read-only verification of inputs (audit must not mutate evidence).
    read_only_failures: list[dict[str, Any]] = []
    rechecked: dict[str, Any] = {}
    for name, p in path_inputs:
        try:
            current_sha = sha256_file(p)
        except AuditInputError as exc:
            read_only_failures.append(
                _failure(
                    "READ_ONLY_INPUT_MISSING",
                    name,
                    str(exc),
                    path=str(p),
                )
            )
            continue
        old_sha = next(
            (
                item.get("sha256")
                for item in inputs
                if item.get("path") == str(p) and item.get("sha256")
            ),
            None,
        )
        if old_sha is not None and old_sha != current_sha:
            read_only_failures.append(
                _failure(
                    "READ_ONLY_VIOLATION",
                    name,
                    "an input file changed during the read-only audit",
                    path=str(p),
                    before=old_sha,
                    after=current_sha,
                )
            )
        rechecked[name] = current_sha
    read_only_report = {
        "checked": True,
        "ok": not read_only_failures,
        "failures": read_only_failures,
        "input_count": len(path_inputs),
    }

    # 6. Self-policy check: this tool imports stdlib only, never product code.
    policy = check_tool_execution_policy()
    policy_failures: list[dict[str, Any]] = []
    if not policy["ok"]:
        policy_failures.append(
            _failure(
                "TOOL_EXECUTION_POLICY_VIOLATION",
                "tool_imports",
                "audit tool imports a module outside its allowlisted stdlib set",
                unexpected_imports=policy.get("unexpected_imports"),
                product_imports=policy.get("product_imports"),
            )
        )
    policy_report = {
        "checked": True,
        "ok": policy["ok"],
        "failures": policy_failures,
        **policy,
    }

    failures: list[dict[str, Any]] = []
    failures.extend(contracts_report["failures"])
    failures.extend(readiness_hash_report["failures"])
    failures.extend(baseline_report["failures"])
    failures.extend(scope_report["failures"])
    failures.extend(read_only_failures)
    failures.extend(policy_failures)

    scope_counts = scope_report.get("counts", {}) if isinstance(scope_report, dict) else {}
    report: dict[str, Any] = {
        "contract": REPORT_CONTRACT,
        "tool_contract": TOOL_CONTRACT,
        "tool": "tools/r7/audit_wave13_independent_qa.py",
        "status": "PASS" if not failures else "FAIL",
        "ok": not failures,
        "summary": {
            "failure_count": len(failures),
            "failure_codes": sorted(
                {failure["code"] for failure in failures if failure.get("code")}
            ),
            "contract_labels": [spec["label"] for spec in CONTRACT_SPECS],
            "contract_mismatch_fields": sorted(
                {
                    str(failure.get("field"))
                    for failure in failures
                    if failure.get("code")
                    in {
                        "CONTRACT_MISMATCH",
                        "READINESS_SOURCE_CONTRACT_MISMATCH",
                        "APPROVAL_SOURCE_CONTRACT_MISMATCH",
                        "UNKNOWN_APPROVAL_CONTRACT_LABEL",
                    }
                    and failure.get("field") is not None
                }
            ),
            "mutations_applied": len(mutations_applied),
            "baseline_sha_split_ok": baseline_report["ok"],
            "readiness_source_hashes_checked": readiness_hash_report["checked"],
            "scope_checked": bool(scope_report.get("checked")),
            "scope_unexpected_changes": scope_counts.get("unexpected", 0),
            "scope_changed": scope_counts.get("changed", 0),
            "scope_added": scope_counts.get("added", 0),
            "scope_deleted": scope_counts.get("deleted", 0),
            "read_only_ok": read_only_report["ok"],
            "tool_policy_ok": policy_report["ok"],
        },
        "failures": failures,
        "mutations_applied": mutations_applied,
        "checks": {
            "contracts": contracts_report,
            "readiness_source_hashes": readiness_hash_report,
            "baseline_sha_split": baseline_report,
            "scope": scope_report,
            "read_only_verification": read_only_report,
            "tool_execution_policy": policy_report,
        },
        "inputs": inputs,
        "execution": {
            "product_modules_imported": [],
            "molecular_input_opened": False,
            "scoring_called": False,
            "docking_called": False,
            "minimization_called": False,
            "worker_executed": False,
            "network_called": False,
            "subprocess_called": False,
            "read_only": True,
            "self_check": policy_report,
        },
    }
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _emit_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))


def _json_bytes(payload: Any) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _report_output_guard(
    out_path: str | os.PathLike[str],
    payload_bytes: bytes,
    protected_roots: Sequence[str | os.PathLike[str]],
) -> dict[str, Any]:
    out = Path(out_path)
    if out.exists():
        if not out.is_file():
            raise AuditInputError(f"report output exists but is not a file: {out}")
        existing = out.read_bytes()
        if existing == payload_bytes:
            return {
                "path": str(out.resolve()),
                "written": False,
                "action": "allow_identical",
            }
        raise AuditInputError(
            f"refusing to overwrite existing report with different bytes: {out}"
        )
    resolved_out = out.resolve()
    for root in protected_roots:
        if root is None:
            continue
        root_resolved = Path(root).resolve()
        try:
            resolved_out.relative_to(root_resolved)
        except ValueError:
            continue
        raise AuditInputError(
            f"refusing to write report inside protected evidence directory: "
            f"{resolved_out} (root {root_resolved})"
        )
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "xb") as handle:
            handle.write(payload_bytes)
    except FileExistsError as exc:
        raise AuditInputError(
            f"report output appeared concurrently; refusing overwrite: {out}"
        ) from exc
    except OSError as exc:
        raise AuditInputError(f"cannot write report {out}: {exc}") from exc
    return {"path": str(resolved_out), "written": True, "action": "wrote_new"}


def _merge_allowlist_sources(
    allowlist_json: str | None,
    role_paths: Sequence[str] | None,
) -> dict[str, list[str]] | None:
    merged: dict[str, list[str]] = {}
    if allowlist_json:
        data = _load_json_file(Path(allowlist_json), "allowlist json")
        if not isinstance(data, dict):
            raise AuditInputError("allowlist json must be a role->paths object")
        for role, paths in data.items():
            if not isinstance(role, str) or not isinstance(paths, (list, tuple, str)):
                raise AuditInputError(
                    "allowlist json must map role strings to path lists"
                )
            if isinstance(paths, str):
                paths = [paths]
            merged.setdefault(role, []).extend(str(p) for p in paths)
    for item in role_paths or []:
        if "=" not in item:
            raise AuditInputError(
                f"--allow expects ROLE=PATH, got {item!r}"
            )
        role, path = item.split("=", 1)
        if not role or not path:
            raise AuditInputError(f"--allow expects ROLE=PATH, got {item!r}")
        merged.setdefault(role, []).append(path)
    return merged or None


def _read_mutation(
    mutation_json: str | None, mutation_file: str | None
) -> Any:
    if mutation_json and mutation_file:
        raise AuditInputError(
            "pass --mutation-json or --mutation-file, not both"
        )
    if mutation_file:
        try:
            raw = Path(mutation_file).read_text(encoding="utf-8")
        except OSError as exc:
            raise AuditInputError(
                f"cannot read mutation file {mutation_file}: {exc}"
            ) from exc
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AuditInputError(f"mutation file is not valid JSON: {exc}") from exc
    if mutation_json:
        try:
            return json.loads(mutation_json)
        except json.JSONDecodeError as exc:
            raise AuditInputError(f"--mutation-json is not valid JSON: {exc}") from exc
    return None


def _protected_input_parents(args: argparse.Namespace) -> list[Path]:
    roots: list[Path] = []
    for attr in (
        "approval_request",
        "readiness",
        "baseline_json",
        "file_sha_manifest",
        "source_pins",
    ):
        value = getattr(args, attr, None)
        if value and not (
            attr == "approval_request"
            and isinstance(value, str)
            and value.lstrip().startswith("{")
        ):
            roots.append(Path(value).resolve().parent)
    for root in getattr(args, "protected_root", None) or []:
        roots.append(Path(root).resolve())
    return roots


def _cmd_audit(args: argparse.Namespace) -> int:
    mutation = _read_mutation(args.mutation_json, args.mutation_file)
    allowlist = _merge_allowlist_sources(args.allowlist_json, args.allow)
    approval_arg: Any = args.approval_request
    approval_json_arg: Any = None
    if args.approval_json is not None:
        if args.approval_request is not None:
            raise AuditInputError(
                "pass --approval-request or --approval-json, not both"
            )
        approval_json_arg = args.approval_json
        approval_arg = None
    if approval_arg is None and approval_json_arg is None:
        raise AuditInputError(
            "one of --approval-request or --approval-json is required"
        )
    source_files = list(args.source_file or [])
    report = run_audit(
        approval_request=approval_arg,
        approval_json=approval_json_arg,
        readiness=args.readiness,
        source_root=args.source_root,
        source_files=source_files,
        baseline_json=args.baseline_json,
        file_sha_manifest=args.file_sha_manifest,
        source_pins=args.source_pins,
        mutation=mutation,
        manifest_root=args.manifest_root,
        verify_manifest_entries=args.verify_manifest_entries,
        scope_root=args.scope_root,
        scope_allowlist=allowlist,
        scope_paths=args.scope or None,
        baseline_source_root=args.baseline_source_root,
    )
    if args.json_out:
        protected = _protected_input_parents(args)
        output_guard = _report_output_guard(
            args.json_out, _json_bytes(report), protected
        )
    else:
        output_guard = None
    displayed = dict(report)
    if output_guard is not None:
        displayed["report_output"] = output_guard
    _emit_json(displayed)
    return 0 if report["ok"] else 1


def _cmd_scope(args: argparse.Namespace) -> int:
    allowlist = _merge_allowlist_sources(args.allowlist_json, args.allow)
    scope = audit_change_scope(
        baseline_json=args.baseline_json,
        current_root=args.current_root,
        baseline_source_root=args.baseline_source_root,
        scopes=args.scope or None,
        ownership=allowlist,
        file_sha_manifest=args.file_sha_manifest,
        manifest_root=args.manifest_root,
    )
    report = {
        "contract": REPORT_CONTRACT,
        "tool_contract": TOOL_CONTRACT,
        "tool": "tools/r7/audit_wave13_independent_qa.py",
        "status": "PASS" if scope["ok"] else "FAIL",
        "ok": scope["ok"],
        "failures": scope["failures"],
        "scope": scope,
    }
    if args.json_out:
        protected = []
        for attr in (
            "baseline_json",
            "baseline_source_root",
            "file_sha_manifest",
        ):
            value = getattr(args, attr, None)
            if value:
                p = Path(value).resolve()
                protected.append(p if p.is_dir() else p.parent)
        for root in getattr(args, "protected_root", None) or []:
            protected.append(Path(root).resolve())
        output_guard = _report_output_guard(
            args.json_out, _json_bytes(report), protected
        )
    else:
        output_guard = None
    displayed = dict(report)
    if output_guard is not None:
        displayed["report_output"] = output_guard
    _emit_json(displayed)
    return 0 if scope["ok"] else 1


def _cmd_check_write(args: argparse.Namespace) -> int:
    if args.content is not None and args.content_file is not None:
        raise AuditInputError("pass --content or --content-file, not both")
    result = guard_evidence_write(
        target=args.target,
        content=args.content,
        content_file=args.content_file,
        expected_sha256=args.expected_sha256,
        manifest=args.manifest,
        manifest_root=args.manifest_root,
        allow_new=not args.no_allow_new,
    )
    _emit_json(result)
    return 0 if result["ok"] else 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="audit_wave13_independent_qa.py",
        description="Independent read-only QA for R7 SF-1B Wave 13.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    audit = sub.add_parser("audit", help="run the full read-only QA audit")
    audit.add_argument("--approval-request", help="approval-request.json path")
    audit.add_argument(
        "--approval-json",
        help="approval-request JSON string (in-memory; useful for tamper tests)",
    )
    audit.add_argument("--readiness", required=True, help="readiness.json path")
    audit.add_argument(
        "--source-root",
        help="repo/source root from which known source files are read statically",
    )
    audit.add_argument(
        "--source-file",
        action="append",
        default=[],
        help="explicit source module file (repeatable)",
    )
    audit.add_argument("--baseline-json", required=True, help="baseline.json path")
    audit.add_argument(
        "--file-sha-manifest", required=True, help="FILE-SHA.tsv path"
    )
    audit.add_argument("--source-pins", help="optional source-pins.json path")
    audit.add_argument("--manifest-root", help="root for FILE-SHA.tsv paths")
    audit.add_argument(
        "--verify-manifest-entries",
        action="store_true",
        help="verify every FILE-SHA.tsv entry against --manifest-root",
    )
    audit.add_argument(
        "--mutation-json",
        help="in-memory mutation spec; {\"approval\":{...}} or a bare approval patch",
    )
    audit.add_argument("--mutation-file", help="path to a mutation spec JSON file")
    audit.add_argument(
        "--scope-root",
        help="current tree root for ownership-aware change-scope audit",
    )
    audit.add_argument(
        "--scope",
        action="append",
        default=[],
        help="relative scope path for added-file detection (repeatable)",
    )
    audit.add_argument("--allowlist-json", help="role -> path patterns JSON file")
    audit.add_argument(
        "--allow",
        action="append",
        default=[],
        help="ROLE=PATH allowlist entry (repeatable)",
    )
    audit.add_argument(
        "--baseline-source-root",
        help="baseline source tree copy for snapshot integrity verification",
    )
    audit.add_argument("--json-out", help="write report JSON to a new/identical file")
    audit.add_argument(
        "--protected-root",
        action="append",
        default=[],
        help="extra directory in which --json-out must not write",
    )
    audit.set_defaults(func=_cmd_audit)

    scope = sub.add_parser("scope", help="ownership-aware change-scope audit")
    scope.add_argument("--baseline-json", required=True)
    scope.add_argument("--current-root", required=True)
    scope.add_argument("--baseline-source-root")
    scope.add_argument("--scope", action="append", default=[])
    scope.add_argument("--allowlist-json")
    scope.add_argument("--allow", action="append", default=[])
    scope.add_argument("--file-sha-manifest")
    scope.add_argument("--manifest-root")
    scope.add_argument("--json-out")
    scope.add_argument("--protected-root", action="append", default=[])
    scope.set_defaults(func=_cmd_scope)

    for name in ("check-write", "guard-write"):
        check = sub.add_parser(
            name, help="check a proposed evidence write without writing"
        )
        check.add_argument("--target", required=True)
        check.add_argument("--content")
        check.add_argument("--content-file")
        check.add_argument("--expected-sha256")
        check.add_argument("--manifest")
        check.add_argument("--manifest-root")
        check.add_argument(
            "--no-allow-new",
            action="store_true",
            help="refuse a new target as well",
        )
        check.set_defaults(func=_cmd_check_write)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    known_commands = {"audit", "scope", "check-write", "guard-write"}
    if args_list and args_list[0] not in known_commands and args_list[0] not in {
        "-h",
        "--help",
    }:
        args_list = ["audit"] + args_list
    parser = _build_parser()
    try:
        args = parser.parse_args(args_list)
        return int(args.func(args))
    except AuditInputError as exc:
        _emit_json(
            {
                "contract": REPORT_CONTRACT,
                "status": "ERROR",
                "ok": False,
                "failures": [
                    {
                        "code": "INPUT_ERROR",
                        "field": "",
                        "detail": str(exc),
                    }
                ],
            }
        )
        return 2
    except SystemExit:
        raise
    except Exception as exc:  # fail closed on any unexpected tool error
        _emit_json(
            {
                "contract": REPORT_CONTRACT,
                "status": "ERROR",
                "ok": False,
                "failures": [
                    {
                        "code": "INTERNAL_ERROR",
                        "field": "",
                        "detail": f"{type(exc).__name__}: {exc}",
                    }
                ],
            }
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
