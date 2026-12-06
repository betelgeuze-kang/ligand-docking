"""Unapplied public H0-preserving history reset proposal; no runtime adapter.

Only caller-supplied source bytes are parsed. This module never opens a source,
imports a provider, creates a real history, or executes the proposed method.
The new method delegates all real validation and construction to the existing
policy. Its synthetic tests establish delegation, not source/runtime admission.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
import hashlib


ORIGINAL_SOURCE_BYTES = 28687
ORIGINAL_SOURCE_SHA256 = "77a7ba2223fced69513c250f9e7ce85708af69d0b5cca2a4d375743b204227d8"
ORIGINAL_AST_SHA256 = "180fbda50d5f207e1d388cbdbec71c4aec7241d18aceba13c90f3ea9ea936cc1"
ORIGINAL_SUPPORT_AST_SHA256 = {
    "_verified_point": "80012e72d4c4555d088db3c868c8c1b02191176af688641ea9c40bb321060ec9",
    "_history": "efc4238a730761a1b0c0045aa5972b5333e1b514d29ed5c0141d3d209f2e9fc8",
    "initial_history": "5d38e1eb2973e98b7fbf04e3d0246d51469675a444ded277b166251daeaa51f1",
    "_verified_history": "00d97ed61a4b3e4d92fdc5c4bc93a6003a5a85f01a4b2bfb444e2568071f3b74",
}
TARGET_CLASS = "ActiveBallLBFGS"
METHOD_NAME = "reset_history_preserving_h0"
METHOD_SOURCE = """def reset_history_preserving_h0(self, point, history):
    point = self._verified_point(point)
    normalized = self._verified_history(history, point)
    return self._history(point, (), normalized.h0_nm2_mol_per_kj)
"""
_SUPPORT_SIGNATURES = {
    "_verified_point": ("self", "point"),
    "_verified_history": ("self", "history", "point"),
    "_history": ("self", "point", "pairs", "h0"),
    "initial_history": ("self", "point"),
}


class HistoryControlRefusal(ValueError):
    """The pinned source or selected additive seam was not established."""


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise HistoryControlRefusal(message)


def _ast_sha(node: ast.AST) -> str:
    raw = ast.dump(node, annotate_fields=True, include_attributes=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _parse(raw: bytes) -> ast.Module:
    try:
        return ast.parse(raw.decode("utf-8"))
    except (UnicodeError, SyntaxError, ValueError, RecursionError) as error:
        raise HistoryControlRefusal("source is not supported UTF-8 Python AST") from error


def _bound_names(node: ast.AST) -> set[str]:
    # Named class-level assignments can shadow a method after definition.
    return {part.id for part in ast.walk(node)
            if type(part) is ast.Name and type(part.ctx) is ast.Store}


def _selected_class(tree: ast.Module) -> ast.ClassDef:
    matches = [node for node in tree.body
               if type(node) is ast.ClassDef and node.name == TARGET_CLASS]
    _need(len(matches) == 1, "target class must occur exactly once at module scope")
    selected = matches[0]
    _need(not selected.decorator_list and not selected.bases and not selected.keywords
          and not getattr(selected, "type_params", ()), "target class shape changed")
    for node in tree.body:
        if node is not selected:
            _need(TARGET_CLASS not in _bound_names(node), "target class is rebound")
    return selected


def _support_method(cls: ast.ClassDef, name: str) -> ast.FunctionDef:
    candidates = [node for node in cls.body
                  if type(node) is ast.FunctionDef and node.name == name]
    _need(len(candidates) == 1, f"support method {name} must occur exactly once")
    selected = candidates[0]
    args = selected.args
    _need(not selected.decorator_list, f"decorated support method {name} is unsupported")
    _need(not args.posonlyargs and not args.vararg and not args.kwonlyargs
          and not args.kwarg and not args.defaults and not args.kw_defaults,
          f"support method {name} signature changed")
    _need(tuple(arg.arg for arg in args.args) == _SUPPORT_SIGNATURES[name],
          f"support method {name} argument roles changed")
    for node in cls.body:
        if node is not selected:
            if type(node) in (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef):
                _need(node.name != name, f"support method {name} is duplicated")
            else:
                _need(name not in _bound_names(node), f"support method {name} is rebound")
    return selected


@dataclass(frozen=True, slots=True)
class ResetHistoryProposal:
    """Static evidence only; ``module_ast`` remains an unapplied AST."""

    module_ast: ast.Module
    source_bytes: int
    source_sha256: str
    original_ast_sha256: str
    proposed_ast_sha256: str
    method_ast_sha256: str
    support_ast_sha256: tuple[tuple[str, str], ...]
    evidence_namespace: str
    original_ast_preserved: bool = True
    original_source_modified: bool = False
    source_execution_count: int = 0
    physical_launch_allowed: bool = False
    actual_history_created: bool = False
    actual_api_qualified: bool = False


def _append_pinned(
    source: bytes, *, expected_bytes: int, expected_sha256: str,
    evidence_namespace: str, expected_support_ast: dict[str, str] | None = None,
    expected_original_ast: str | None = None,
) -> ResetHistoryProposal:
    """Shared static transformation; synthetic tests supply their own fixture pin."""
    _need(type(source) is bytes, "source must be exact bytes")
    _need(type(expected_bytes) is int and expected_bytes > 0, "source byte pin must be a positive int")
    _need(type(expected_sha256) is str and len(expected_sha256) == 64
          and all(char in "0123456789abcdef" for char in expected_sha256), "invalid source SHA256 pin")
    _need(type(evidence_namespace) is str
          and evidence_namespace in ("PINNED_UNAPPLIED_ORIGINAL", "SYNTHETIC_MARKER_ONLY"),
          "unsupported evidence namespace")
    if evidence_namespace == "PINNED_UNAPPLIED_ORIGINAL":
        _need(expected_bytes == ORIGINAL_SOURCE_BYTES and expected_sha256 == ORIGINAL_SOURCE_SHA256,
              "original evidence namespace requires the fixed original source pin")
    source_sha = hashlib.sha256(source).hexdigest()
    _need(len(source) == expected_bytes and source_sha == expected_sha256, "source bytes/SHA256 changed")
    tree = _parse(source)
    original_ast = _ast_sha(tree)
    if expected_original_ast is not None:
        _need(type(expected_original_ast) is str and original_ast == expected_original_ast,
              "original/compiler AST fingerprint changed")
    cls = _selected_class(tree)
    for node in cls.body:
        if type(node) in (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef):
            _need(node.name != METHOD_NAME, "reset helper already exists")
        else:
            _need(METHOD_NAME not in _bound_names(node), "reset helper name is already bound")
    support = {name: _ast_sha(_support_method(cls, name)) for name in _SUPPORT_SIGNATURES}
    if expected_support_ast is not None:
        _need(type(expected_support_ast) is dict and set(expected_support_ast) == set(support),
              "support AST fingerprint roster changed")
        _need(all(type(expected_support_ast[name]) is str
                  and support[name] == expected_support_ast[name] for name in support),
              "support method AST fingerprint changed")
    added = _parse(METHOD_SOURCE.encode("ascii")).body[0]
    _need(type(added) is ast.FunctionDef, "reset prototype is not a plain method")
    cls.body.append(added)
    ast.fix_missing_locations(tree)
    proposed_ast = _ast_sha(tree)
    # Remove exactly the appended node to verify every original AST member.
    _need(cls.body.pop() is added and _ast_sha(tree) == original_ast, "original AST changed")
    cls.body.append(added)
    return ResetHistoryProposal(
        module_ast=tree, source_bytes=len(source), source_sha256=source_sha,
        original_ast_sha256=original_ast, proposed_ast_sha256=proposed_ast,
        method_ast_sha256=_ast_sha(added), support_ast_sha256=tuple(sorted(support.items())),
        evidence_namespace=evidence_namespace,
    )


def propose_reset_history(source: bytes) -> ResetHistoryProposal:
    """Propose the additive method for the fixed installed source; never apply it.

    Fresh ``initial_history(point)`` uses the policy's initial H0. This proposal
    creates a separate public operation retaining the fully verified history H0.
    It does not execute a numerical direction or E/F evaluation, produce a real
    history, or grant admission. Every original method AST remains unchanged.
    A new built wheel and source/runtime checks are still required before use.
    """
    return _append_pinned(
        source, expected_bytes=ORIGINAL_SOURCE_BYTES, expected_sha256=ORIGINAL_SOURCE_SHA256,
        evidence_namespace="PINNED_UNAPPLIED_ORIGINAL",
        expected_original_ast=ORIGINAL_AST_SHA256,
        expected_support_ast=ORIGINAL_SUPPORT_AST_SHA256,
    )
