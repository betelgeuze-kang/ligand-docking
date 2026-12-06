"""Bounded loaded-policy/source correspondence; no policy import or file reads.

The trusted caller supplies freshly pinned bytes and an absolute candidate path.
Source-defined code is compiled, never executed. This does not authenticate the
filesystem chain, stdlib/native bodies, generated dataclass bodies, builtins,
concurrent global mutation, physical authority, or saved185 restoration.
"""
from __future__ import annotations
import __future__ as _future
import ast
import builtins
import dataclasses as _dc
import hashlib
import importlib.machinery as _machinery
import json
import math
import os
import re
import sys
import types

POLICY_NAMESPACE = 'betelgeuze_product.active_ball_lbfgs_v1'
POLICY_BYTES = 28921
POLICY_SHA256 = 'ec01cb4036b0cb3332f505ae5911b7f71187974f3624e573855fb735dc261dff'
_STANDARD = {'__future__': _future, 'dataclasses': _dc, 'hashlib': hashlib,
             'json': json, 'math': math, 're': re}
_GENERATED_METHODS = {'__init__', '__repr__', '__eq__', '__hash__',
                      '__setattr__', '__delattr__', '__getstate__', '__setstate__'}
_BINDING_KEY = object()


class PolicySourceGuardRefusal(ValueError):
    """Selected source/body correspondence was not established."""


def _need(value, message):
    if not value:
        raise PolicySourceGuardRefusal(message)


def _literal(value):
    kind = type(value)
    if value is Ellipsis:
        return ('ellipsis',)
    if kind in (type(None), bool, int, str, bytes):
        return (kind.__name__, value)
    if kind is float:
        return ('float', value.hex())
    if kind in (tuple, list):
        return (kind.__name__, tuple(_literal(v) for v in value))
    if kind is frozenset:
        return ('frozenset', tuple(sorted((_literal(v) for v in value), key=repr)))
    if kind is dict:
        _need(all(type(k) is str for k in value), 'non-string literal mapping key')
        return ('dict', tuple((k, _literal(value[k])) for k in sorted(value)))
    raise PolicySourceGuardRefusal('unsupported literal/runtime metadata type')


def _code(value):
    _need(type(value) is types.CodeType, 'callable code is not exact CodeType')
    constants = tuple(_code(v) if type(v) is types.CodeType else _literal(v)
                      for v in value.co_consts)
    attributes = ('co_argcount', 'co_posonlyargcount', 'co_kwonlyargcount',
                  'co_nlocals', 'co_stacksize', 'co_flags', 'co_code', 'co_names',
                  'co_varnames', 'co_filename', 'co_name', 'co_firstlineno',
                  'co_freevars', 'co_cellvars', 'co_lnotab')
    result = tuple((name, _literal(getattr(value, name))) for name in attributes)
    for name in ('co_linetable', 'co_exceptiontable', 'co_qualname'):
        if hasattr(value, name):
            result += ((name, _literal(getattr(value, name))),)
    return ('code', result, constants)


def _doc(node):
    return ast.get_docstring(node, clean=False)


def _annotations(node):
    result = {}
    args = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
    args += [arg for arg in (node.args.vararg, node.args.kwarg) if arg is not None]
    for arg in args:
        if arg.annotation is not None:
            result[arg.arg] = ast.unparse(arg.annotation)
    if node.returns is not None:
        result['return'] = ast.unparse(node.returns)
    return result


def _direct_code(parent, name):
    found = [v for v in parent.co_consts if type(v) is types.CodeType and v.co_name == name]
    _need(len(found) == 1, 'compiled source symbol is not unique: ' + name)
    return found[0]


def _function_state(func, node, expected, module, qualname):
    _need(type(func) is types.FunctionType, 'selected callable is not exact FunctionType: ' + qualname)
    _need(func.__globals__ is module.__dict__, 'selected callable globals differ: ' + qualname)
    _need(_literal((func.__name__, func.__qualname__, func.__module__, func.__doc__))
          == _literal((node.name, qualname, module.__name__, _doc(node))),
          'selected callable metadata differs: ' + qualname)
    _need(func.__closure__ is None and not expected.co_freevars,
          'selected source closure is unsupported: ' + qualname)
    _need(_code(func.__code__) == _code(expected), 'selected callable code differs: ' + qualname)
    defaults = tuple(ast.literal_eval(v) for v in node.args.defaults) or None
    kwdefaults = {a.arg: ast.literal_eval(v) for a, v in zip(node.args.kwonlyargs, node.args.kw_defaults)
                  if v is not None} or None
    _need(_literal(func.__defaults__) == _literal(defaults), 'selected defaults differ: ' + qualname)
    _need(_literal(func.__kwdefaults__) == _literal(kwdefaults), 'selected keyword defaults differ: ' + qualname)
    _need(_literal(func.__annotations__) == _literal(_annotations(node)), 'selected annotations differ: ' + qualname)
    _need(type(func.__dict__) is dict and not func.__dict__, 'selected callable extra attributes: ' + qualname)


def _template(raw, path):
    _need(type(raw) is bytes and 0 < len(raw) <= 1024 * 1024, 'source bytes required/bounded')
    _need(type(path) is str and '\x00' not in path and os.path.isabs(path)
          and os.path.normpath(path) == path, 'canonical absolute caller source path required')
    try:
        tree = ast.parse(raw, filename=path)
        compiled = compile(raw, path, 'exec', dont_inherit=True, optimize=0)
    except (SyntaxError, ValueError, UnicodeError, RecursionError) as error:
        raise PolicySourceGuardRefusal('source is not supported Python') from error
    imports, literals, regexes, functions, classes = {}, {}, {}, {}, {}
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                _need(alias.name in _STANDARD, 'nonstdlib selected import unsupported')
                name = alias.asname or alias.name
                imports[name] = _STANDARD[alias.name]
        elif isinstance(node, ast.ImportFrom):
            _need(node.level == 0 and node.module in _STANDARD, 'relative/project import unsupported')
            for alias in node.names:
                _need(alias.name != '*', 'star import unsupported')
                name = alias.asname or alias.name
                imports[name] = getattr(_STANDARD[node.module], alias.name)
        elif isinstance(node, ast.Assign):
            _need(len(node.targets) == 1 and type(node.targets[0]) is ast.Name, 'global assignment unsupported')
            name = node.targets[0].id
            if isinstance(node.value, ast.Call) and ast.unparse(node.value.func) == 're.compile':
                _need(len(node.value.args) == 1 and not node.value.keywords, 'regex declaration unsupported')
                pattern = ast.literal_eval(node.value.args[0])
                _need(type(pattern) is str, 'regex pattern must be literal text')
                regexes[name] = (pattern, re.compile(pattern).flags)
            else:
                literals[name] = ast.literal_eval(node.value)
        elif isinstance(node, ast.FunctionDef):
            _need(not node.decorator_list and node.name not in functions, 'module function decoration/duplicate unsupported')
            functions[node.name] = (node, _direct_code(compiled, node.name))
        elif isinstance(node, ast.ClassDef):
            _need(node.name not in classes, 'class duplicate unsupported')
            classes[node.name] = (node, _direct_code(compiled, node.name))
        elif isinstance(node, ast.Expr) and type(node.value) is ast.Constant and type(node.value.value) is str:
            pass
        else:
            raise PolicySourceGuardRefusal('selected module top-level source unsupported')
    for group in (imports, literals, regexes, functions, classes):
        _need(not names.intersection(group), 'module source symbol rebound')
        names.update(group)
    _need(imports.get('annotations') is _future.annotations, 'future annotations contract required')
    return tree, imports, literals, regexes, functions, classes, names


def _class_state(cls, node, class_code, module, pointers, count):
    _need(type(cls) is type, 'selected class metatype differs: ' + node.name)
    _need(_literal((cls.__name__, cls.__qualname__, cls.__module__))
          == _literal((node.name, node.name, module.__name__)),
          'selected class metadata differs: ' + node.name)
    expected_bases = tuple(getattr(builtins, base.id) for base in node.bases if type(base) is ast.Name)
    _need(len(expected_bases) == len(node.bases) and cls.__bases__ == (expected_bases or (object,)),
          'selected class bases differ: ' + node.name)
    pointers[node.name] = cls
    members = dict(vars(cls))
    _need(all(type(k) is str for k in members), 'non-string class owned key')
    methods, values, fields = {}, {}, {}
    for part in node.body:
        if isinstance(part, ast.FunctionDef):
            _need(part.name not in methods, 'class source method duplicate')
            methods[part.name] = part
        elif isinstance(part, ast.Assign):
            _need(len(part.targets) == 1 and type(part.targets[0]) is ast.Name, 'class source assignment unsupported')
            values[part.targets[0].id] = ast.literal_eval(part.value)
        elif isinstance(part, ast.AnnAssign):
            _need(type(part.target) is ast.Name and part.value is None, 'dataclass field defaults unsupported')
            fields[part.target.id] = ast.unparse(part.annotation)
        elif isinstance(part, ast.Pass) or (isinstance(part, ast.Expr) and type(part.value) is ast.Constant and type(part.value.value) is str):
            pass
        else:
            raise PolicySourceGuardRefusal('class source statement unsupported')
    decorated = bool(node.decorator_list)
    allowed = {'__module__', '__doc__', '__dict__', '__weakref__'} | set(methods) | set(values)
    for name, value in values.items():
        _need(name in members and _literal(members[name]) == _literal(value), 'class literal differs: ' + name)
        if name == '__slots__':
            allowed.update(value)
            for slot in value:
                descriptor = members.get(slot)
                _need(type(descriptor) is types.MemberDescriptorType and descriptor.__objclass__ is cls,
                      'class slot descriptor differs')
                pointers[node.name + '.' + slot] = descriptor
    if decorated:
        _need(len(node.decorator_list) == 1 and ast.unparse(node.decorator_list[0]) == 'dataclass(frozen=True, slots=True)',
              'dataclass source decorator unsupported')
        _need(not methods and not values, 'selected dataclass handwritten members unsupported')
        allowed |= set(fields) | _GENERATED_METHODS | {'__annotations__', '__slots__', '__dataclass_params__',
                                                      '__dataclass_fields__', '__match_args__'}
        _need(_literal(members.get('__annotations__')) == _literal(fields), 'dataclass annotations differ')
        _need(members.get('__slots__') == tuple(fields) and members.get('__match_args__') == tuple(fields),
              'dataclass field/slot roster differs')
        params = members.get('__dataclass_params__')
        _need(type(params) is _dc._DataclassParams and all(type(v) is bool for v in
              (params.init, params.repr, params.eq, params.order, params.unsafe_hash, params.frozen)) and
              (params.init, params.repr, params.eq, params.order, params.unsafe_hash, params.frozen)
              == (True, True, True, False, False, True), 'dataclass params differ')
        roster = members.get('__dataclass_fields__')
        _need(type(roster) is dict and all(type(k) is str for k in roster)
              and tuple(roster) == tuple(fields), 'dataclass field roster differs')
        for name, annotation in fields.items():
            field = roster[name]
            _need(type(field) is _dc.Field and type(field.name) is str and field.name == name
                  and type(field.type) is str and field.type == annotation,
                  'dataclass field declaration differs')
            _need(field.default is _dc.MISSING and field.default_factory is _dc.MISSING
                  and field.init is True and field.repr is True and field.compare is True and field.hash is None
                  and field.kw_only is False and field._field_type is _dc._FIELD
                  and type(field.metadata) is types.MappingProxyType and len(field.metadata) == 0,
                  'dataclass field options differ')
            descriptor = members.get(name)
            _need(type(descriptor) is types.MemberDescriptorType and descriptor.__objclass__ is cls,
                  'dataclass slot descriptor differs')
            pointers[node.name + '.' + name] = descriptor
        for name in _GENERATED_METHODS:
            value = members.get(name)
            _need(type(value) is types.FunctionType, 'generated dataclass member shape differs')
            pointers[node.name + '.' + name] = value
    else:
        _need(not fields and _literal(cls.__doc__) == _literal(_doc(node)), 'plain class annotation/doc differs')
    _need(not set(members) - allowed, 'unexpected owned class member: ' + node.name)
    for name, part in methods.items():
        value = members.get(name)
        if part.decorator_list:
            _need(len(part.decorator_list) == 1 and ast.unparse(part.decorator_list[0]) == 'property'
                  and type(value) is property and value.fset is None and value.fdel is None
                  and _literal(value.__doc__) == _literal(_doc(part)),
                  'property descriptor differs: ' + name)
            pointers[node.name + '.' + name + ':property'] = value
            value = value.fget
        _function_state(value, part, _direct_code(class_code, name), module, node.name + '.' + name)
        pointers[node.name + '.' + name] = value
        count[0] += 1


@_dc.dataclass(frozen=True, slots=True)
class PolicySourceProof:
    evidence_namespace: str
    source_sha256: str
    source_defined_functions_verified: int
    source_defined_methods_and_getters_verified: int
    classes_checked: int
    selected_binding_pointers_unchanged: bool
    complete_loaded_body_attested: bool = False
    actual_saved185_restore_or_physical_authority: bool = False
    unverified_scopes: tuple = ('stdlib/native dependency bodies and linked libraries',
                               'generated dataclass bodies/defaults/closures (pointer stability only)',
                               'pre-bind export/class allocation provenance',
                               'builtins and concurrent/arbitrary global runtime mutation',
                               'filesystem-chain/import-owner authority and actual saved185 state')


class PolicySourceBinding:
    """Compile-once expected source; freshly check selected runtime state each call."""
    def __init__(self, module, source_bytes, source_path, namespace, *, _key=None):
        _need(_key is _BINDING_KEY, 'use a source-binding entry point')
        _need(type(module) is types.ModuleType, 'already-loaded exact ModuleType required')
        _need(type(module.__name__) is str, 'module name must be plain text')
        self._module = module
        self._module_name = module.__name__
        self._path = source_path
        self._namespace = namespace
        self._source_sha = hashlib.sha256(source_bytes).hexdigest()
        self._template = _template(source_bytes, source_path)
        self._pointers = None
        self.verify()

    def verify(self):
        module = self._module
        _need(type(module) is types.ModuleType, 'bound module type differs')
        _need(type(module.__name__) is str and module.__name__ == self._module_name
              and type(module.__file__) is str and module.__file__ == self._path and module.__spec__ is not None
              and type(module.__spec__) is _machinery.ModuleSpec and type(module.__spec__.origin) is str
              and module.__spec__.origin == self._path and type(module.__spec__.name) is str
              and module.__spec__.name == module.__name__ and type(module.__package__) is str
              and module.__package__ == module.__name__.rpartition('.')[0],
              'bound module origin/namespace differs')
        _need(type(module.__loader__) is _machinery.SourceFileLoader
              and module.__spec__.loader is module.__loader__
              and type(module.__loader__.name) is str and module.__loader__.name == module.__name__
              and type(module.__loader__.path) is str and module.__loader__.path == self._path,
              'bound source loader metadata differs')
        tree, imports, literals, regexes, functions, classes, names = self._template
        internal = {'__name__', '__doc__', '__package__', '__loader__', '__spec__', '__file__', '__cached__', '__builtins__'}
        _need(all(type(k) is str for k in module.__dict__) and set(module.__dict__) == names | internal
              and _literal(module.__doc__) == _literal(_doc(tree)), 'module owned roster/doc differs')
        _need(module.__dict__['__builtins__'] is builtins.__dict__, 'module builtins mapping differs')
        pointers = {'module': module, 'loader': module.__loader__, 'spec': module.__spec__}
        for name, expected in imports.items():
            _need(module.__dict__[name] is expected, 'import alias differs: ' + name)
            pointers[name] = expected
        for name, expected in literals.items():
            _need(_literal(module.__dict__[name]) == _literal(expected), 'module literal differs: ' + name)
        for name, (pattern, flags) in regexes.items():
            value = module.__dict__[name]
            _need(type(value) is re.Pattern and type(value.pattern) is str and value.pattern == pattern and value.flags == flags,
                  'compiled regex declaration differs: ' + name)
            pointers[name] = value
        for name, (node, expected) in functions.items():
            value = module.__dict__[name]
            _function_state(value, node, expected, module, name)
            pointers[name] = value
        methods = [0]
        for name, (node, code) in classes.items():
            _class_state(module.__dict__[name], node, code, module, pointers, methods)
        if self._pointers is None:
            self._pointers = pointers
        else:
            _need(set(pointers) == set(self._pointers) and all(value is self._pointers[name] for name, value in pointers.items()),
                  'selected binding pointer replaced')
        return PolicySourceProof(self._namespace, self._source_sha, len(functions), methods[0], len(classes), True)


def bind_loaded_policy_source(module, *, source_bytes, source_path):
    """Check fixed policy bytes at the trusted caller's exact isolated path.

    This function does not read files or import policy. Call binding.verify()
    immediately before each separately authorized synthetic factory/direction
    call. It cannot make an arbitrary caller/path a filesystem authority.
    """
    _need(type(source_bytes) is bytes and len(source_bytes) == POLICY_BYTES
          and hashlib.sha256(source_bytes).hexdigest() == POLICY_SHA256, 'fixed policy source byte pin differs')
    _need(type(module) is types.ModuleType and module.__name__ == POLICY_NAMESPACE, 'fixed policy namespace differs')
    _need(sys.implementation.name == 'cpython' and sys.version_info[:3] == (3, 10, 12)
          and sys.flags.optimize == 0, 'require planned CPython3.10.12 nonoptimized code comparison')
    return PolicySourceBinding(module, source_bytes, source_path, 'PINNED_GENERATED_POLICY_SOURCE_ONLY', _key=_BINDING_KEY)


def bind_generated_fixture_source(module, *, source_bytes, source_path):
    """Own toy-test helper; cannot produce the real-policy evidence namespace."""
    _need(type(module) is types.ModuleType and module.__name__ != POLICY_NAMESPACE,
          'fixture namespace cannot promote real policy')
    return PolicySourceBinding(module, source_bytes, source_path, 'SYNTHETIC_FIXTURE_ONLY', _key=_BINDING_KEY)
