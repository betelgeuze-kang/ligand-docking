"""Selected raw-body boundaries for trusted generated CPU worker operations.

This guard gives no physical admission. Python profiling is thread-local and
an exception from a profiler disables it: a sticky failed close prevents a
trusted operation from reporting success, but cannot contain arbitrary Python
which catches a denial and keeps executing. Torch/native dependency closure,
external owner/lease/exclusion custody and process containment are unqualified.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
from dataclasses import dataclass
import os
import sys
import threading
import traceback
from types import BuiltinFunctionType, CodeType, FunctionType


class WorkerGuardRefusal(RuntimeError):
    pass


def _need(condition, message):
    if not condition:
        raise WorkerGuardRefusal(message)


def _detail(caught):
    if caught is None:
        return None
    return {"type": type(caught).__name__, "message": str(caught)[:2048],
            "traceback": "".join(traceback.format_exception(type(caught), caught, caught.__traceback__))[-8192:]}


@dataclass(frozen=True, slots=True)
class _Rule:
    name: str
    function: FunctionType
    code: CodeType
    globals: dict
    builtins: dict


class WorkerBoundaryGuard:
    """One generated cached C-slot, one owner and two trusted worker roots."""

    def __init__(self, backend, model, algorithm, owner_evaluate):
        backend.verify(model)
        _need(type(algorithm) is FunctionType and type(owner_evaluate) is FunctionType,
              "exact source functions required")
        self._backend, self._model = backend, model
        self._algorithm, self._owner_evaluate = algorithm, owner_evaluate
        self._algorithm_code, self._owner_code = algorithm.__code__, owner_evaluate.__code__
        self._owner_pid, self._owner_tid = os.getpid(), threading.get_ident()
        self._lock, self._local = threading.RLock(), threading.local()
        self._failed, self._reserved, self._acknowledged = False, 0, False
        self._initial_count = model.evaluation_count
        _need(type(self._initial_count) is int, "exact integer initial count required")
        self._operations, self._operation_codes, self._receipts, self._started = {}, {}, [], set()
        core, cached = backend.core, backend.cached
        selected = {
            "reserve": core._Counter.reserve,
            "core.evaluate": core.PreparedReceptorModel.evaluate,
            "core._evaluate": core.PreparedReceptorModel._evaluate,
            "cached.evaluate": cached.CachedReceptorModel.evaluate,
            "cached._evaluate": cached.CachedReceptorModel._evaluate,
            "core.prepare": core.prepare_receptor_model,
            "cached.prepare": cached.prepare_cached_receptor_model,
            "bonded": cached._bonded, "receptor_pairs": cached._receptor_pairs,
            "cross": cached._cross, "local_bonded": cached._local_bonded_chunk,
            "local_pair": cached._local_pair_chunk, "pair_parameters": cached._pair_parameters,
            "subset": cached._local_subset, "scatter": cached._scatter,
            "core.bonded": core._bonded_chunk, "core.pair": core._pair_chunk,
            "ordinary": core._ordinary,
            "grad": core.torch.autograd.grad, "backward": core.torch.autograd.backward,
            "tensor.backward": core.torch.Tensor.backward,
            "engine": core.torch.autograd.graph._engine_run_backward,
        }
        _need(all(type(function) is FunctionType for function in selected.values()),
              "selected Python function roster changed")
        self._rules = {id(function.__code__): _Rule(name, function, function.__code__, function.__globals__, function.__builtins__)
                       for name, function in selected.items()}
        _need(len(self._rules) == len(selected), "selected code identities must be unique")
        self._by_name = {rule.name: rule for rule in self._rules.values()}
        self._links = []
        for label, namespace, names in (
            ("core", vars(core), ("_bonded_chunk", "_pair_chunk", "_ordinary", "prepare_receptor_model")),
            ("cached", vars(cached), ("_bonded", "_receptor_pairs", "_cross", "_local_bonded_chunk", "_local_pair_chunk", "_pair_parameters", "_local_subset", "_scatter", "prepare_cached_receptor_model")),
            ("counter", vars(core._Counter), ("reserve",)),
            ("core-model", vars(core.PreparedReceptorModel), ("evaluate", "_evaluate")),
            ("cached-model", vars(cached.CachedReceptorModel), ("evaluate", "_evaluate")),
            ("autograd", vars(core.torch.autograd), ("grad", "backward", "_engine_run_backward")),
            ("tensor", vars(core.torch.Tensor), ("backward",)),
            ("graph", vars(core.torch.autograd.graph), ("_engine_run_backward",)),
        ):
            for name in names:
                self._links.append((label + "." + name, namespace, name, namespace[name]))
        self._links = tuple(self._links)
        self._torch = core.torch
        self._native_getters = (core.torch.get_num_threads, core.torch.get_num_interop_threads)
        self._engine = core.torch.autograd.Variable._execution_engine
        self._run_backward = self._engine.run_backward

    def _selected(self):
        for rule in self._rules.values():
            _need(rule.function.__code__ is rule.code and rule.function.__globals__ is rule.globals
                  and rule.function.__builtins__ is rule.builtins,
                  "selected function body/globals changed: " + rule.name)
        for label, namespace, name, function in self._links:
            _need(namespace.get(name) is function, "selected API/source pointer changed: " + label)
        _need(self._torch.autograd.Variable._execution_engine is self._engine,
              "selected C engine identity changed")

    def _native(self):
        _need(self._torch.get_num_threads is self._native_getters[0]
              and self._torch.get_num_interop_threads is self._native_getters[1]
              and self._native_getters[0]() == 1 and self._native_getters[1]() == 1,
              "native intra/inter-op1 required")

    def _base(self):
        _need(os.getpid() == self._owner_pid and not self._failed, "failed/foreign guard cannot be reused")
        try:
            self._backend.verify(self._model)
            self._selected()
            self._native()
            _need(self._algorithm.__code__ is self._algorithm_code
                  and self._owner_evaluate.__code__ is self._owner_code, "candidate body identity changed")
        except BaseException:
            with self._lock:
                self._failed = True
            raise

    def assert_binding(self, backend, model, algorithm, owner_evaluate):
        _need(backend is self._backend and model is self._model
              and algorithm is self._algorithm and owner_evaluate is self._owner_evaluate,
              "guard must bind the exact candidate backend/model/body graph")
        self._base()

    def _deny(self, state, label):
        state["denial"] = label
        with self._lock:
            self._failed = True
        raise WorkerGuardRefusal(label)

    def _ancestor(self, frame, names):
        parent = frame.f_back
        while parent is not None and parent is not self._local.state["boundary"]:
            if any(parent.f_code is self._by_name[name].code
                   and parent.f_globals is self._by_name[name].globals for name in names):
                return True
            parent = parent.f_back
        return False

    def _python_entry(self, state, frame, rule):
        if self._failed:
            self._deny(state, "failed guard blocks another selected body")
        try:
            self._selected()
        except WorkerGuardRefusal as error:
            self._deny(state, str(error))
        if frame.f_globals is not rule.globals or frame.f_builtins is not rule.builtins \
                or rule.function.__code__ is not rule.code:
            self._deny(state, "raw body identity changed: " + rule.name)
        role, name = state["role"], rule.name
        if role == "setup":
            self._deny(state, "setup raw E/F/reserve/prepare denied: " + name)
        if name == "reserve":
            args = frame.f_locals
            cap = args.get("cap")
            if role != "owner_C" or threading.get_ident() != self._owner_tid \
                    or args.get("self") is not self._model._counter \
                    or type(cap) is not int or cap != self._model._spec.max_evaluations \
                    or frame.f_back.f_code is not self._owner_code \
                    or frame.f_back.f_globals is not self._owner_evaluate.__globals__ \
                    or frame.f_back.f_builtins is not self._owner_evaluate.__builtins__:
                self._deny(state, "reserve role/receiver/cap/caller denied")
            with self._lock:
                if self._reserved:
                    self._deny(state, "additional reserve denied")
                self._reserved = 1
            state["reserve_frame"] = frame
            self._native()
            return
        if role not in ("internal", "cross"):
            self._deny(state, "owner raw E/F denied: " + name)
        if name in ("core.evaluate", "core._evaluate", "cached.evaluate", "cached._evaluate",
                    "core.prepare", "cached.prepare", "backward", "tensor.backward"):
            self._deny(state, "worker raw public/private evaluator/prepare/backward denied: " + name)
        parent = frame.f_back
        parent_code = parent.f_code
        root_code = self._operation_codes[role]
        allowed = {
            "bonded": ("internal", (root_code,)),
            "receptor_pairs": ("internal", (root_code,)),
            "cross": ("cross", (root_code,)),
            "local_bonded": ("internal", (self._by_name["bonded"].code,)),
            "pair_parameters": ("internal", (self._by_name["receptor_pairs"].code,)),
            "core.bonded": ("internal", (self._by_name["local_bonded"].code,)),
        }
        if name in allowed:
            expected_role, parents = allowed[name]
            if role != expected_role or not any(parent_code is code for code in parents):
                self._deny(state, "wrong worker role/parent denied: " + name)
        elif name == "local_pair":
            if role == "cross":
                valid = parent_code is self._by_name["cross"].code
            else:
                # The immutable nested flush closure belongs to receptor_pairs.
                valid = any(parent_code is code for code in self._by_name["receptor_pairs"].code.co_consts
                            if type(code) is CodeType and code.co_name == "flush")
            if not valid:
                self._deny(state, "pair chunk parent denied")
        elif name == "core.pair":
            if parent_code is not self._by_name["local_pair"].code:
                self._deny(state, "raw core pair chunk denied")
        elif name in ("subset", "scatter"):
            if parent_code is not self._by_name["local_pair"].code \
                    and not (role == "internal" and parent_code is self._by_name["local_bonded"].code):
                self._deny(state, "subset/scatter parent denied")
        elif name == "ordinary":
            expected = "cross" if role == "cross" else "pair_parameters"
            if parent_code is not self._by_name[expected].code:
                self._deny(state, "parameter parent denied")
        elif name == "grad":
            if parent_code is not self._by_name["core.pair"].code \
                    and not (role == "internal" and parent_code is self._by_name["core.bonded"].code):
                self._deny(state, "raw grad denied outside admitted kernel")
        elif name == "engine":
            if not self._ancestor(frame, ("grad",)):
                self._deny(state, "raw engine wrapper denied")
        else:
            self._deny(state, "unassigned worker body denied: " + name)
        args = frame.f_locals
        if "spec" in args and args["spec"] is not self._model._spec:
            self._deny(state, "worker spec identity denied")
        if name in ("receptor_pairs", "cross", "pair_parameters") and args.get("parent") is not self._model._parent:
            self._deny(state, "worker parent model denied")
        if name in ("bonded", "receptor_pairs", "cross"):
            closures = self._closure[role]
            xyz = args.get("xyz") if name != "cross" else args.get("receptor")
            if xyz is not closures["receptor"]:
                self._deny(state, "worker receptor input identity denied")
            if name == "bonded" and args.get("parent_rows") is not self._model._variable_bonded:
                self._deny(state, "worker bonded partition denied")
            if name == "cross" and (args.get("ligand") is not closures["ligand"]
                                    or args.get("receptor_force") is not closures["cross_force"]
                                    or args.get("ligand_force") is not closures["ligand_force"]):
                self._deny(state, "worker cross input/buffer identity denied")
            if name != "cross" and args.get("force") is not closures["internal_force"]:
                self._deny(state, "worker internal buffer identity denied")
        self._native()

    def _profile(self, frame, event, arg):
        state = self._local.state
        if threading.get_ident() != state["thread"] or os.getpid() != self._owner_pid:
            self._deny(state, "foreign profile thread/process")
        if event == "call":
            rule = self._rules.get(id(frame.f_code))
            if rule is not None:
                state["entries"][rule.name] = state["entries"].get(rule.name, 0) + 1
                self._python_entry(state, frame, rule)
            elif state["role"] in ("internal", "cross") and frame.f_code is self._operation_codes[state["role"]]:
                if frame.f_globals is not self._algorithm.__globals__ or state["root_entries"]:
                    self._deny(state, "worker root identity/reentry denied")
                state["root_entries"] = 1
        elif event == "return" and frame is state.get("reserve_frame"):
            state["reserve_return"] = arg
        elif event == "c_call" and type(arg) is BuiltinFunctionType \
                and type(arg.__self__) is type(self._engine) and arg.__name__ == "run_backward":
            try:
                self._selected()
            except WorkerGuardRefusal as error:
                self._deny(state, str(error))
            if arg.__self__ is not self._engine or self._failed \
                    or state["role"] not in ("internal", "cross") or not self._ancestor(frame, ("grad",)):
                self._deny(state, "raw C run_backward denied")
            state["entries"]["C.run_backward"] = state["entries"].get("C.run_backward", 0) + 1

    def arm_workers(self, internal, cross):
        self._base()
        caller = sys._getframe(1)
        _need(threading.get_ident() == self._owner_tid and caller.f_code is self._algorithm_code
              and caller.f_globals is self._algorithm.__globals__ and self._acknowledged,
              "workers need the exact owner algorithm and successful reservation")
        operations, closures = {}, {}
        for role, operation, name in (("internal", internal, "internal_task"), ("cross", cross, "cross_task")):
            codes = [code for code in self._algorithm_code.co_consts if type(code) is CodeType and code.co_name == name]
            _need(type(operation) is FunctionType and len(codes) == 1 and operation.__code__ is codes[0]
                  and operation.__globals__ is self._algorithm.__globals__, "exact worker root required")
            closed = dict(zip(operation.__code__.co_freevars, (cell.cell_contents for cell in operation.__closure__)))
            _need(closed.get("parent") is self._model._parent and closed.get("spec") is self._model._spec,
                  "worker closure model/spec graph differs")
            operations[role], closures[role] = operation, closed
        self._operations, self._closure = operations, closures
        self._operation_codes = {role: operation.__code__ for role, operation in operations.items()}

    @contextmanager
    def context(self, role, operation=None):
        try:
            _need(type(role) is str and role in ("setup", "owner_C", "internal", "cross"), "exact guard role required")
            _need(sys.getprofile() is None, "existing profiler refused without replacement")
            self._base()
            if role in ("setup", "owner_C"):
                _need(threading.get_ident() == self._owner_tid, "owner context on foreign thread")
            else:
                _need(threading.get_ident() != self._owner_tid, "worker context must run on a worker thread")
                _need(operation is self._operations.get(role), "registered worker operation required")
                _need(operation.__code__ is self._operation_codes[role]
                      and operation.__globals__ is self._algorithm.__globals__, "registered worker body changed")
                current = dict(zip(operation.__code__.co_freevars, (cell.cell_contents for cell in operation.__closure__)))
                _need(set(current) == set(self._closure[role])
                      and all(current[key] is self._closure[role][key] for key in current), "registered worker closure changed")
            _need(not hasattr(self._local, "state"), "nested guard context refused")
            with self._lock:
                _need(role not in self._started, "guard role cannot be entered twice")
                self._started.add(role)
        except BaseException as caught:
            with self._lock:
                self._failed = True
                self._receipts.append({"role": role if type(role) is str else "<invalid>", "thread_ident": threading.get_ident(),
                    "entries": {}, "denial": str(caught)[:2048],
                    "profile_lost_or_foreign": False, "reserve_return": None, "root_entries": 0,
                    "primary_error": _detail(caught), "close_error": None,
                    "status": "REFUSED_BEFORE_OPERATION", "physical_admission": False})
            raise
        state = {"role": role, "thread": threading.get_ident(), "boundary": sys._getframe(2),
                 "entries": {}, "root_entries": 0, "denial": None, "reserve_return": None}
        self._local.state = state
        callback = self._profile
        error = None
        sys.setprofile(callback)
        try:
            yield
        except BaseException as caught:
            error = caught
            raise
        finally:
            state["profile_lost_or_foreign"] = sys.getprofile() is not callback
            sys.setprofile(None)
            del self._local.state
            closure_error = None
            try:
                if state["denial"] or state["profile_lost_or_foreign"]:
                    raise WorkerGuardRefusal("sticky denial or lost/foreign worker profiler")
                self._backend.verify(self._model)
                self._selected()
                self._native()
                if role == "owner_C":
                    index = state["reserve_return"]
                    _need(type(index) is int and index == self._initial_count + 1
                          and type(self._model.evaluation_count) is int and self._model.evaluation_count == index,
                          "reserve entry is not a successful exact integer return/count delta")
                    self._acknowledged = True
                elif role in ("internal", "cross"):
                    _need(state["root_entries"] == 1, "worker root was not entered exactly once")
            except BaseException as caught:
                closure_error = caught
            if error is not None or closure_error is not None:
                with self._lock:
                    self._failed = True
            with self._lock:
                self._receipts.append({"role": role, "thread_ident": state["thread"], "entries": state["entries"],
                    "denial": state["denial"], "profile_lost_or_foreign": state["profile_lost_or_foreign"],
                    "reserve_return": state["reserve_return"], "root_entries": state["root_entries"],
                    "primary_error": _detail(error), "close_error": _detail(closure_error),
                    "status": "FAILED" if error is not None or closure_error is not None else "COMPLETE",
                    "physical_admission": False})
            if error is None and closure_error is not None:
                raise closure_error

    def receipts(self):
        with self._lock:
            return tuple(copy.deepcopy(receipt) for receipt in self._receipts)

    def require_complete(self):
        _need(not self._failed and self._reserved == 1 and self._acknowledged,
              "guard failed or reservation was not successfully acknowledged")
        _need({receipt["role"] for receipt in self._receipts} - {"setup"} == {"owner_C", "internal", "cross"},
              "complete owner and both worker receipts required")
