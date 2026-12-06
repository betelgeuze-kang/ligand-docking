"""Selected marker-only ligand internal control-flow boundaries.

No installed molecular import or admission. The original public control-flow
AST may run only with generated metadata/provider/capture markers; actual
context, graph, evaluator, force, grad and observation qualification is false.
Profiler denial disables profiling and cannot contain arbitrary caught retry.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
from dataclasses import dataclass
import os
import sys
import threading
import traceback
from types import BuiltinFunctionType, FunctionType, MappingProxyType


class InternalGuardRefusal(RuntimeError):
    pass


def _need(ok, message):
    if not ok:
        raise InternalGuardRefusal(message)


def _error(error):
    if error is None:
        return None
    return {"type": type(error).__name__, "message": str(error)[:2048],
            "traceback": "".join(traceback.format_exception(type(error), error, error.__traceback__))[-8192:]}


def _primitive(value):
    if type(value) is dict:
        _need(all(type(key) is str for key in value), "marker metadata string keys required")
        return ("dict", tuple((key, _primitive(item)) for key, item in sorted(value.items())))
    if type(value) is tuple:
        return ("tuple", tuple(_primitive(item) for item in value))
    if type(value) is float:
        return ("float", value.hex())
    for kind in (str, int, bool, type(None)):
        if type(value) is kind:
            return (kind.__name__, value)
    raise InternalGuardRefusal("unsupported generated metadata primitive")


@dataclass(frozen=True, slots=True)
class MarkerRule:
    name: str
    function: FunctionType
    parents: tuple[str, ...]


class InternalMarkerGuard:
    """One generated owned ledger and one exact public AST control-flow call."""

    def __init__(self, model, public, rules, links, *, native_getters, real_functions, real_engine,
                 observation_type, provider_type):
        _need(type(public) is FunctionType and type(rules) is tuple and type(links) is tuple,
              "exact generated source/rule/link roles required")
        namespace = public.__globals__
        _need(type(namespace.get("__name__")) is str
              and namespace["__name__"] == "_generated_internal_marker_only"
              and type(model) is namespace.get("GeneratedPreparedInternalControl"),
              "only exact generated marker model/control namespace allowed")
        self.model, self.public, self.ledger = model, public, model._ledger
        self._pid, self._tid = os.getpid(), threading.get_ident()
        self._failed, self._started, self._state, self._receipts = False, set(), None, []
        self._rules = {}
        self._functions = {}
        for rule in (MarkerRule("public", public, ("wrapper",)),) + rules:
            _need(type(rule) is MarkerRule and type(rule.function) is FunctionType and type(rule.name) is str
                  and type(rule.parents) is tuple and all(type(name) is str for name in rule.parents), "exact marker rule required")
            function = rule.function
            _need(function.__globals__ is namespace, "marker functions must share the generated control namespace")
            _need(id(function.__code__) not in self._rules and rule.name not in self._functions,
                  "unique marker code/name required")
            self._rules[id(function.__code__)] = rule
            self._functions[rule.name] = (function, function.__code__, function.__globals__, function.__builtins__,
                                           function.__defaults__, function.__kwdefaults__)
        self._links = links
        self._getters = native_getters
        _need(type(real_functions) is tuple and all(type(value) is FunctionType for value in real_functions),
              "selected actual Python deny roster required")
        self._real_functions = tuple((value, value.__code__, value.__globals__, value.__builtins__) for value in real_functions)
        self._engine = real_engine
        self._observation_type, self._provider_type = observation_type, provider_type
        self._result = None
        self._members = (model._parameters, model._parameters.base_parameters, model._template_bytes, self.ledger.lock, self.ledger.seen,
                         self.ledger.evaluated_seen, self.ledger.reservations, self.ledger.attempts, self.ledger.recoveries)
        self._initial_count = self.ledger.count
        _need(type(self._initial_count) is int and self._initial_count >= 0, "exact initial count required")
        self._identity = model._marker_identity
        _need(type(self._identity) is dict and type(self._identity.get("max_evaluations")) is int
              and self._identity["max_evaluations"] >= self._initial_count, "exact marker identity/cap required")
        self._identity_snapshot = _primitive(self._identity)
        self._initial_sets = tuple(frozenset(value) for value in
                                  (self.ledger.seen, self.ledger.evaluated_seen, self.ledger.reservations))
        self._initial_attempts = len(self.ledger.attempts)
        self._wrapper = None

    def bind(self, wrapper):
        _need(type(wrapper) is GeneratedInternalCall and self._wrapper is None, "exact one wrapper required")
        self._wrapper = wrapper
        self._wrapper_function = GeneratedInternalCall.evaluate
        self._wrapper_code = self._wrapper_function.__code__

    def _verify(self):
        _need(not self._failed and os.getpid() == self._pid and threading.get_ident() == self._tid,
              "failed/foreign internal guard cannot be reused")
        _need(self.model._ledger is self.ledger and self.model._marker_identity is self._identity
              and _primitive(self._identity) == self._identity_snapshot, "owned generated ledger/metadata changed")
        _need(type(self._identity.get("max_evaluations")) is int
              and type(self._identity.get("atom_count")) is int
              and type(self._identity.get("frame_id")) is str, "marker metadata exact roles changed")
        current = (self.model._parameters, self.model._parameters.base_parameters, self.model._template_bytes, self.ledger.lock, self.ledger.seen,
                   self.ledger.evaluated_seen, self.ledger.reservations, self.ledger.attempts, self.ledger.recoveries)
        _need(all(value is bound for value, bound in zip(current, self._members)), "owned generated member graph changed")
        _need(type(self.ledger.count) is int and self._initial_count <= self.ledger.count <= self._initial_count + 1,
              "exact generated ledger count/highwater required")
        for name, (function, code, namespace, builtins, defaults, kwdefaults) in self._functions.items():
            _need(function.__code__ is code and function.__globals__ is namespace and function.__builtins__ is builtins
                  and function.__defaults__ is defaults and function.__kwdefaults__ is kwdefaults,
                  "selected marker code/environment changed: " + name)
        for namespace, key, expected in self._links:
            _need((type(namespace) is dict or type(namespace) is MappingProxyType)
                  and type(key) is str and namespace.get(key) is expected,
                  "selected marker/source API pointer changed")
        for function, code, namespace, builtins in self._real_functions:
            _need(function.__code__ is code and function.__globals__ is namespace and function.__builtins__ is builtins,
                  "selected actual grad/backward body changed")
        _need(self._getters[0]() == 1 and self._getters[1]() == 1, "native intra/inter-op1 required")
        if self._wrapper is not None:
            _need(GeneratedInternalCall.evaluate is self._wrapper_function
                  and self._wrapper_function.__code__ is self._wrapper_code
                  and self._wrapper.guard is self, "exact wrapper/guard body identity changed")

    def _deny(self, message):
        self._failed = True
        if self._state is not None:
            self._state["denial"] = message
        raise InternalGuardRefusal(message)

    def _is(self, frame, name):
        if frame is None:
            return False
        if name == "wrapper":
            return frame.f_code is self._wrapper_code and frame.f_globals is self._wrapper_function.__globals__
        _, code, namespace, builtins, _, _ = self._functions[name]
        return frame.f_code is code and frame.f_globals is namespace and frame.f_builtins is builtins

    def _reservation(self, frame):
        state, ledger = self._state, self.ledger
        root = state.get("public_frame")
        _need(root is not None and frame is root, "exact public reservation frame required")
        args = root.f_locals
        index, attempt = args.get("index"), args.get("attempt")
        _need(type(ledger.count) is int and ledger.count == self._initial_count + 1
              and type(index) is int and index == ledger.count and type(attempt) is dict
              and len(ledger.attempts) == self._initial_attempts + 1 and ledger.attempts[-1] is attempt,
              "inline reservation needs exact index/count delta and appended owned attempt")
        _need(attempt.get("evaluation_index") == index and type(attempt.get("evaluation_index")) is int
              and attempt.get("coordinate_key") == args.get("key")
              and attempt.get("evaluated_coordinates_angstrom_sha256") == args.get("evaluated_key")
              and attempt.get("reservation_sha256") == args.get("reservation")
              and args.get("ledger") is ledger and ledger.in_progress is True,
              "inline reservation key/receiver/state graph differs")
        expected = (args["key"], args["evaluated_key"], args["reservation"])
        for original, current, key in zip(self._initial_sets,
                (ledger.seen, ledger.evaluated_seen, ledger.reservations), expected):
            _need(type(current) is set and current == set(original) | {key}, "inline reservation exclusion delta differs")
        state["reservation_acknowledged"] = True
        state["index"] = index
        state["attempt"] = attempt

    def _entry(self, frame, rule):
        state, name = self._state, rule.name
        if self._failed:
            self._deny("failed marker guard blocks another selected body")
        self._verify()
        if state["role"] == "setup":
            self._deny("setup selected body denied: " + name)
        if name == "public":
            parent = frame.f_back
            if self._wrapper is None or not self._is(parent, "wrapper") \
                    or parent.f_locals.get("self") is not self._wrapper \
                    or frame.f_locals.get("self") is not self.model or state["entries"][name] != 1:
                self._deny("public marker receiver/wrapper/reentry denied")
            for key in ("xyz_nm", "expected_coordinate_key", "reservation_sha256"):
                if frame.f_locals.get(key) is not parent.f_locals.get(key):
                    self._deny("public marker input identity differs")
            if type(self.ledger.count) is not int or self.ledger.count != self._initial_count:
                self._deny("public marker initial count/highwater changed")
            state["public_frame"] = frame
            return
        if not any(self._is(frame.f_back, parent) for parent in rule.parents):
            self._deny("wrong marker phase/parent denied: " + name)
        root = state.get("public_frame")
        current = frame
        while current is not None and current is not root:
            current = current.f_back
        if current is None:
            self._deny("selected marker lacks exact public ancestry")
        args, original = frame.f_locals, root.f_locals
        if name == "context":
            if args.get("self") is not self.model:
                self._deny("marker context receiver differs")
            return
        if name == "ledger_lock":
            if args.get("self") is not self.ledger.lock:
                self._deny("owned marker ledger lock receiver differs")
            if not state["reservation_acknowledged"]:
                state["reservation_gate_entered"] = True
            return
        self._reservation(root)
        attempt = state["attempt"]
        if name == "template":
            if attempt.get("status") != "PENDING" or attempt.get("provider_entered") is not False \
                    or args.get("raw") is not self.model._template_bytes:
                self._deny("template marker reservation/bytes differs")
        elif name == "with_coordinates":
            if args.get("self") is not state.get("template_return") or args.get("tensor") is not original.get("tensor") \
                    or type(args.get("operation")) is not str or args.get("operation") != "fresh_nm_ligand_internal_observation" \
                    or args.get("operation_evidence_sha256") is not original.get("reservation"):
                self._deny("system marker receiver/input differs")
        elif name in ("domain", "system_hash"):
            if args.get("system") is not original.get("system"):
                self._deny("metadata marker system differs")
        elif name == "evaluator_init":
            if args.get("parameters") is not self.model._parameters or args.get("solvation") is not None:
                self._deny("evaluator marker parameters/solvation differs")
            state["evaluator"] = args.get("self")
        elif name == "graph":
            if args.get("coordinates") is not original["system"].coordinates \
                    or args.get("config") is not state.get("graph_config") or args.get("cell") is not None:
                self._deny("graph marker input differs")
        elif name == "graph_config":
            options = args.get("kwargs")
            if type(options) is not dict or type(options.get("cutoff_angstrom")) is not float \
                    or options.get("cutoff_angstrom") != self.model._parameters.base_parameters.cutoff_angstrom \
                    or type(options.get("max_neighbors")) is not int \
                    or options.get("max_neighbors") != max(1, self._identity["atom_count"] - 1) \
                    or type(options.get("max_atoms_per_cell")) is not int \
                    or options.get("max_atoms_per_cell") != self._identity["atom_count"]:
                self._deny("graph marker configuration differs")
            state["graph_config"] = args.get("self")
        elif name == "provider":
            if args.get("self") is not state.get("evaluator") or args.get("system") is not original.get("system") \
                    or args.get("neighbors") is not original.get("neighbors") \
                    or attempt.get("provider_entered") is not True or attempt.get("provider_returned") is not False \
                    or state["entries"][name] != 1:
                self._deny("provider marker receiver/input/entered chronology differs")
            state["provider_boundary_admitted"] = True
        elif name in ("extension", "base_force"):
            parameters = self.model._parameters if name == "extension" else self.model._parameters.base_parameters
            if args.get("system") is not original.get("system") or args.get("neighbors") is not original.get("neighbors") \
                    or args.get("parameters") is not parameters:
                self._deny("force marker owned graph differs")
        elif name == "recovery":
            if attempt.get("provider_returned") is not True or args.get("result") is not state.get("provider_return") \
                    or type(args.get("result")) is not self._provider_type \
                    or args.get("provider_coordinates") is not original.get("provider_coordinates"):
                self._deny("recovery marker requires exact normal provider return")
        elif name == "capture":
            if args.get("self") is not self.model or args.get("result") is not state.get("provider_return") \
                    or type(args.get("index")) is not int or args["index"] != state["index"] \
                    or self.ledger.recoveries.get(state["index"]) is not state.get("recovery_return") \
                    or type(self.ledger.recoveries.get(state["index"])) is not bytes \
                    or type(attempt.get("provider_recovery_sha256")) is not str:
                self._deny("capture marker receiver/sealed recovery differs")
            if any(args.get(key) is not original.get(key) for key in
                   ("identity", "xyz", "angstrom", "key", "reservation", "system_sha")):
                self._deny("capture marker owned input metadata differs")
        elif name in ("grad_marker", "native_marker"):
            parent = frame.f_back.f_locals
            keys = ("marker_outputs", "marker_inputs") if name == "grad_marker" else ("outputs", "inputs")
            if args.get("outputs") is not parent.get(keys[0]) or args.get("inputs") is not parent.get(keys[1]):
                self._deny("grad/native marker owned argument graph differs")

    def _profile(self, frame, event, arg):
        state = self._state
        if event == "call":
            if any(frame.f_code is code for _, code, _, _ in self._real_functions):
                self._deny("actual Torch grad/backward forbidden in marker-only guard")
            rule = self._rules.get(id(frame.f_code))
            if rule is not None:
                state["entries"][rule.name] = state["entries"].get(rule.name, 0) + 1
                self._entry(frame, rule)
        elif event == "return":
            rule = self._rules.get(id(frame.f_code))
            if rule is not None:
                state[rule.name + "_return"] = arg
                if rule.name == "context" and arg is not self._identity:
                    self._deny("marker context must return exact generated metadata object")
                if rule.name == "public":
                    state["public_return_matches_capture"] = type(arg) is self._observation_type \
                        and arg is state.get("capture_return")
                    self._result = arg
                elif rule.name == "provider":
                    state["normal_marker_provider_return"] = type(arg) is self._provider_type
                elif rule.name == "capture":
                    state["normal_marker_capture_return"] = type(arg) is self._observation_type
        elif event == "c_call" and type(arg) is BuiltinFunctionType \
                and type(arg.__self__) is type(self._engine) and arg.__name__ == "run_backward":
            self._deny("actual C run_backward forbidden in marker-only guard")

    @contextmanager
    def context(self, role):
        try:
            _need(type(role) is str and role in ("setup", "evaluate"), "exact marker phase required")
            _need(sys.getprofile() is None, "existing profiler refused without replacement")
            self._verify()
            _need(self._state is None and role not in self._started, "marker guard phase cannot be reused/nested")
            self._started.add(role)
        except BaseException as caught:
            self._failed = True
            self._receipts.append({"role": role if type(role) is str else "<invalid>", "status": "REFUSED_BEFORE_OPERATION",
                                   "primary_error": _error(caught), "close_error": None, "physical_launch_allowed": False})
            raise
        state = {"role": role, "entries": {}, "denial": None, "reservation_acknowledged": False,
                 "reservation_gate_entered": False, "provider_boundary_admitted": False,
                 "normal_marker_provider_return": False, "normal_marker_capture_return": False,
                 "public_return_matches_capture": False}
        self._state = state
        callback, primary, close = self._profile, None, None
        sys.setprofile(callback)
        try:
            yield
        except BaseException as caught:
            primary = caught
            raise
        finally:
            lost = sys.getprofile() is not callback
            sys.setprofile(None)
            self._state = None
            try:
                _need(not state["denial"] and not lost, "sticky denial or lost/foreign marker profiler")
                self._verify()
            except BaseException as caught:
                close = caught
            if primary is not None or close is not None:
                self._failed = True
            state.pop("public_frame", None)
            state.pop("attempt", None)
            for name in self._functions:
                state.pop(name + "_return", None)
            state.pop("evaluator", None)
            state.pop("graph_config", None)
            observation_error = None
            try:
                count = self.ledger.count
                _need(type(count) is int and count >= 0, "exact final marker count required")
                attempts = copy.deepcopy(self.ledger.attempts)
            except BaseException as caught:
                count, attempts, observation_error = None, None, caught
                self._failed = True
            self._receipts.append(dict(state, status="FAILED" if primary is not None or close is not None or observation_error is not None else "COMPLETE",
                                       profile_lost_or_foreign=lost, primary_error=_error(primary), close_error=_error(close),
                                       observation_error=_error(observation_error),
                                       observed_ledger_count=count, observed_attempts=attempts,
                                       physical_launch_allowed=False, actual_internal_API_qualified=False))
            if primary is None and close is not None:
                raise close
            if primary is None and close is None and observation_error is not None:
                raise observation_error

    def receipts(self):
        return tuple(copy.deepcopy(row) for row in self._receipts)

    def require_complete(self, result):
        row = self._receipts[-1]
        _need(not self._failed and row["role"] == "evaluate" and row["status"] == "COMPLETE"
              and row["reservation_acknowledged"] and row["provider_boundary_admitted"]
              and row["normal_marker_provider_return"] and row["normal_marker_capture_return"]
              and row["public_return_matches_capture"] and result is self._result
              and type(result) is self._observation_type
              and self.ledger.count == self._initial_count + 1
              and self.ledger.attempts[-1].get("status") == "COMPLETE"
              and self.ledger.attempts[-1].get("provider_returned") is True,
              "complete marker chronology required; no actual observation qualification")


class GeneratedInternalCall:
    """Explicit one-use marker wrapper; source/runtime permission stays false."""

    __slots__ = ("_guard", "_guard_identity", "_terminal", "_last")

    def __setattr__(self, name, value):
        raise AttributeError("generated internal binding is immutable")

    def __delattr__(self, name):
        raise AttributeError("generated internal binding is immutable")

    @property
    def guard(self):
        return self._guard

    def __init__(self, guard):
        _need(type(guard) is InternalMarkerGuard, "exact supplied marker guard required")
        for name, value in (("_guard", guard), ("_guard_identity", guard), ("_terminal", False), ("_last", None)):
            object.__setattr__(self, name, value)
        guard.bind(self)
        with guard.context("setup"):
            pass

    def evaluate(self, xyz_nm, *, expected_coordinate_key, reservation_sha256):
        _need(not self._terminal, "terminal marker wrapper cannot retry")
        object.__setattr__(self, "_terminal", True)
        error, result = None, None
        try:
            _need(self._guard is self._guard_identity, "supplied marker guard identity changed")
            with self.guard.context("evaluate"):
                result = self.guard.public(self.guard.model, xyz_nm, expected_coordinate_key=expected_coordinate_key,
                                           reservation_sha256=reservation_sha256)
            self.guard.require_complete(result)
            return result
        except BaseException as caught:
            error = caught
            self._guard_identity._failed = True
            raise
        finally:
            object.__setattr__(self, "_last", {"status": "MARKER_COMPLETE" if error is None else "MARKER_FAILED",
                          "guard_receipts": self._guard_identity.receipts(), "error": _error(error),
                          "retry_allowed": False, "physical_launch_allowed": False,
                          "actual_internal_API_qualified": False})

    @property
    def last_execution(self):
        return copy.deepcopy(self._last)
