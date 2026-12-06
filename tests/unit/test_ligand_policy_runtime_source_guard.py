"""Own generated modules only; never import the molecular policy/provider."""
from dataclasses import asdict
import importlib.machinery
from pathlib import Path
import re
import sys
import types
import unittest

TOOL = Path(__file__).resolve().parents[2] / 'tools/ligand_policy_runtime_source_guard.py'
guard = types.ModuleType('_own_runtime_source_guard_tests')
guard.__file__ = str(TOOL)
sys.modules[guard.__name__] = guard
exec(compile(TOOL.read_bytes(), str(TOOL), 'exec'), guard.__dict__)

SOURCE = b'''"""Generated toy, no molecular source copied."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import json
import math
import re
ALGORITHM_ID = "generated_toy/1"
MAX_DIMENSION = 7
_HASH = re.compile("[a-z]+")
__all__ = ["BallPoint", "ActiveBallLBFGS", "prepare_active_ball_lbfgs"]
class ToyError(ValueError):
    """Generated error."""
@dataclass(frozen=True, slots=True)
class BallPoint:
    value: float
    name: str
class ActiveBallLBFGS:
    __slots__ = ("_value",)
    def __init__(self, value):
        object.__setattr__(self, "_value", value)
    @property
    def value(self):
        """Generated property."""
        return self._value
    def direction(self, history=None):
        return (self._value, history)
def _helper(value: float, *, positive=False) -> float:
    """Generated helper."""
    return value if not positive or value > 0 else 0.0
def prepare_active_ball_lbfgs(*, scale=1.0):
    return ActiveBallLBFGS(_helper(scale))
'''


def fixture():
    module = types.ModuleType('generated_runtime_source_fixture')
    path = '/tmp/generated-runtime-source-fixture.py'
    loader = importlib.machinery.SourceFileLoader(module.__name__, path)
    spec = importlib.machinery.ModuleSpec(module.__name__, loader, origin=path)
    module.__file__, module.__loader__, module.__spec__ = path, loader, spec
    module.__cached__, module.__package__ = spec.cached, ''
    sys.modules[module.__name__] = module
    exec(compile(SOURCE, path, 'exec', dont_inherit=True, optimize=0), module.__dict__)
    return module, path


def clone(function, globals_dict):
    result = types.FunctionType(function.__code__, globals_dict, function.__name__, function.__defaults__)
    result.__kwdefaults__ = None if function.__kwdefaults__ is None else dict(function.__kwdefaults__)
    result.__annotations__ = dict(function.__annotations__)
    result.__qualname__, result.__module__, result.__doc__ = function.__qualname__, function.__module__, function.__doc__
    return result


class RuntimeSourceGuardTests(unittest.TestCase):
    def bind(self):
        module, path = fixture()
        return module, guard.bind_generated_fixture_source(module, source_bytes=SOURCE, source_path=path)

    def refuse_change(self, change):
        module, binding = self.bind()
        change(module)
        with self.assertRaises(guard.PolicySourceGuardRefusal):
            binding.verify()

    def test_positive_fresh_checks_before_after_own_toy_calls(self):
        module, binding = self.bind()
        first = binding.verify()
        toy = module.prepare_active_ball_lbfgs(scale=2.0)
        self.assertEqual(toy.value, 2.0)
        self.assertEqual(toy.direction('toy'), (2.0, 'toy'))
        self.assertEqual(binding.verify(), first)
        receipt = asdict(first)
        self.assertEqual(receipt['evidence_namespace'], 'SYNTHETIC_FIXTURE_ONLY')
        self.assertEqual(receipt['source_defined_functions_verified'], 2)
        self.assertEqual(receipt['source_defined_methods_and_getters_verified'], 3)
        self.assertFalse(receipt['complete_loaded_body_attested'])
        self.assertFalse(receipt['actual_saved185_restore_or_physical_authority'])

    def test_public_pin_gate_rejects_toy_without_policy_import(self):
        module, path = fixture()
        with self.assertRaises(guard.PolicySourceGuardRefusal):
            guard.bind_loaded_policy_source(module, source_bytes=SOURCE, source_path=path)
        self.assertNotIn(guard.POLICY_NAMESPACE, sys.modules)

    def test_direct_constructor_cannot_choose_real_evidence_namespace(self):
        module, path = fixture()
        with self.assertRaises(guard.PolicySourceGuardRefusal):
            guard.PolicySourceBinding(module, SOURCE, path, 'PINNED_GENERATED_POLICY_SOURCE_ONLY')

    def test_fixture_cannot_promote_policy_namespace(self):
        module, path = fixture()
        module.__name__ = guard.POLICY_NAMESPACE
        with self.assertRaises(guard.PolicySourceGuardRefusal):
            guard.bind_generated_fixture_source(module, source_bytes=SOURCE, source_path=path)

    def test_same_function_pointer_wrong_code(self):
        self.refuse_change(lambda m: setattr(m._helper, '__code__', (lambda value: 99).__code__))

    def test_handwritten_method_wrong_code(self):
        self.refuse_change(lambda m: setattr(m.ActiveBallLBFGS.direction, '__code__', (lambda self, history=None: 99).__code__))

    def test_factory_wrong_keyword_default(self):
        self.refuse_change(lambda m: setattr(m.prepare_active_ball_lbfgs, '__kwdefaults__', {'scale': 2.0}))

    def test_default_int_is_not_float_literal(self):
        self.refuse_change(lambda m: setattr(m.prepare_active_ball_lbfgs, '__kwdefaults__', {'scale': 1}))

    def test_positional_method_default_changed(self):
        self.refuse_change(lambda m: setattr(m.ActiveBallLBFGS.direction, '__defaults__', (1,)))

    def test_function_annotation_changed(self):
        self.refuse_change(lambda m: m._helper.__annotations__.update(value='int'))

    def test_function_name_changed(self):
        self.refuse_change(lambda m: setattr(m._helper, '__name__', 'other'))

    def test_function_doc_changed(self):
        self.refuse_change(lambda m: setattr(m._helper, '__doc__', 'changed'))

    def test_function_extra_attributes_changed(self):
        self.refuse_change(lambda m: setattr(m._helper, 'unexpected', True))

    def test_same_code_function_pointer_replaced(self):
        self.refuse_change(lambda m: setattr(m, '_helper', clone(m._helper, m.__dict__)))

    def test_factory_same_code_pointer_replaced(self):
        self.refuse_change(lambda m: setattr(m, 'prepare_active_ball_lbfgs', clone(m.prepare_active_ball_lbfgs, m.__dict__)))

    def test_function_global_dict_replaced(self):
        self.refuse_change(lambda m: setattr(m, '_helper', clone(m._helper, {'__name__': m.__name__})))

    def test_property_getter_body_replaced(self):
        self.refuse_change(lambda m: setattr(m.ActiveBallLBFGS, 'value', property(lambda self: 99)))

    def test_property_doc_changed(self):
        self.refuse_change(lambda m: setattr(m.ActiveBallLBFGS.value, '__doc__', 'changed'))

    def test_property_setter_injected(self):
        self.refuse_change(lambda m: setattr(m.ActiveBallLBFGS, 'value', property(m.ActiveBallLBFGS.value.fget, lambda self, value: None)))

    def test_global_constant_changed(self):
        self.refuse_change(lambda m: setattr(m, 'MAX_DIMENSION', 8))

    def test_mutable_export_roster_changed(self):
        self.refuse_change(lambda m: m.__all__.append('other'))

    def test_imported_module_alias_replaced(self):
        self.refuse_change(lambda m: setattr(m, 'math', types.ModuleType('math')))

    def test_imported_function_alias_replaced(self):
        self.refuse_change(lambda m: setattr(m, 'dataclass', lambda *args, **kwargs: None))

    def test_regex_pattern_or_flags_changed(self):
        self.refuse_change(lambda m: setattr(m, '_HASH', re.compile('[a-z]+', re.ASCII)))

    def test_new_unexpected_module_callable(self):
        self.refuse_change(lambda m: setattr(m, 'extra', lambda: None))

    def test_new_unexpected_class_callable(self):
        self.refuse_change(lambda m: setattr(m.ActiveBallLBFGS, 'extra', lambda self: None))

    def test_class_metadata_changed(self):
        self.refuse_change(lambda m: setattr(m.ActiveBallLBFGS, '__module__', 'other'))

    def test_dataclass_field_type_changed(self):
        self.refuse_change(lambda m: setattr(m.BallPoint.__dataclass_fields__['value'], 'type', 'int'))

    def test_dataclass_field_default_changed(self):
        self.refuse_change(lambda m: setattr(m.BallPoint.__dataclass_fields__['value'], 'default', 1.0))

    def test_dataclass_params_changed(self):
        self.refuse_change(lambda m: setattr(m.BallPoint.__dataclass_params__, 'frozen', False))

    def test_dataclass_generated_callable_pointer_changed_after_bind(self):
        self.refuse_change(lambda m: setattr(m.BallPoint, '__init__', lambda self, *args: None))

    def test_origin_changed(self):
        self.refuse_change(lambda m: setattr(m.__spec__, 'origin', '/tmp/other.py'))

    def test_module_name_changed(self):
        self.refuse_change(lambda m: setattr(m, '__name__', 'other'))

    def test_generated_bodies_remain_explicitly_unverified_before_bind(self):
        module, path = fixture()
        module.BallPoint.__init__ = lambda self, *args: None
        proof = guard.bind_generated_fixture_source(module, source_bytes=SOURCE, source_path=path).verify()
        self.assertIn('generated dataclass bodies/defaults/closures (pointer stability only)', proof.unverified_scopes)
        self.assertFalse(proof.complete_loaded_body_attested)

    def test_wrong_origin_type_refused_without_equality_callback(self):
        module, binding = self.bind()
        calls = []
        class Other:
            def __eq__(self, other):
                calls.append(other)
                return True
        module.__spec__.origin = Other()
        with self.assertRaises(guard.PolicySourceGuardRefusal):
            binding.verify()
        self.assertEqual(calls, [])

    def test_wrong_callable_module_type_refused_without_callback(self):
        module, binding = self.bind()
        calls = []
        class Other:
            def __eq__(self, other):
                calls.append(other)
                return True
        module._helper.__module__ = Other()
        with self.assertRaises(guard.PolicySourceGuardRefusal):
            binding.verify()
        self.assertEqual(calls, [])

    def test_wrong_class_doc_type_refused_without_callback(self):
        module, binding = self.bind()
        calls = []
        class Other:
            def __eq__(self, other):
                calls.append(other)
                return True
        module.ToyError.__doc__ = Other()
        with self.assertRaises(guard.PolicySourceGuardRefusal):
            binding.verify()
        self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
