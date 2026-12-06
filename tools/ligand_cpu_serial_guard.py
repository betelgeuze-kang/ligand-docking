"""Explicit selected cached serial boundary; no physical admission.

Calls the existing model unchanged. Reuses frozen worker guard integrity and
receipt machinery, with a serial ancestry policy. Profiling exceptions disable
profiling: fixed trusted calls unwind and latch failure, but arbitrary code
which catches a denial is not contained. Setup is postrestore binding only.
"""
from __future__ import annotations

import copy
import os
import sys
import threading
from types import BuiltinFunctionType, CodeType, FunctionType

from tools.ligand_cpu_worker_guard import WorkerBoundaryGuard, WorkerGuardRefusal, _detail, _need


class SerialBoundaryGuard(WorkerBoundaryGuard):
    """One exact original cached public call and its single reserved slot."""

    def __init__(self, backend, model):
        super().__init__(backend, model, backend.cached.CachedReceptorModel._evaluate,
                         backend.cached.CachedReceptorModel.evaluate)
        self._wrapper = None
        self._public_return = None
        self._private_return = None
        self._private_started = False

    def bind_wrapper(self, wrapper):
        _need(type(wrapper) is GuardedSerialCached and self._wrapper is None,
              "one exact explicit serial wrapper required")
        self._wrapper = wrapper
        self._wrapper_function = GuardedSerialCached.evaluate
        self._wrapper_code = self._wrapper_function.__code__

    def context(self, role, operation=None):
        selected = role if type(role) is str and role in ("setup", "owner_C") else "<unsupported-serial-role>"
        return super().context(selected, operation)

    def _base(self):
        super()._base()
        if self._wrapper is not None:
            try:
                self._wrapper._verify(backend_verified=True)
                _need(GuardedSerialCached.evaluate is self._wrapper_function
                      and self._wrapper_function.__code__ is self._wrapper_code,
                      "serial wrapper body identity changed")
            except BaseException:
                self._failed = True
                raise

    def _matches(self, frame, name):
        rule = self._by_name[name]
        return frame is not None and frame.f_code is rule.code and frame.f_globals is rule.globals \
            and frame.f_builtins is rule.builtins

    def _private(self, state, frame):
        current = frame
        while current is not None and current is not state["boundary"]:
            if current is state.get("private_frame") and self._matches(current, "cached._evaluate"):
                return current
            current = current.f_back
        self._deny(state, "selected kernel lacks the exact serial private ancestry")

    def _same(self, state, args, source, pairs):
        for target, origin in pairs:
            if args.get(target) is not source.get(origin):
                self._deny(state, "serial input/buffer identity denied: " + target)

    def _python_entry(self, state, frame, rule):
        if state["role"] == "setup":
            return super()._python_entry(state, frame, rule)
        if self._failed or state["role"] != "owner_C":
            self._deny(state, "failed/foreign serial role denied")
        try:
            self._selected()
            self._native()
        except WorkerGuardRefusal as error:
            self._deny(state, str(error))
        if frame.f_globals is not rule.globals or frame.f_builtins is not rule.builtins:
            self._deny(state, "serial raw function environment changed")
        name, args, parent = rule.name, frame.f_locals, frame.f_back
        if name == "cached.evaluate":
            wrapper = self._wrapper
            if wrapper is None or parent is not state["boundary"] \
                    or parent.f_code is not self._wrapper_code \
                    or parent.f_globals is not self._wrapper_function.__globals__ \
                    or parent.f_locals.get("self") is not wrapper \
                    or args.get("self") is not self._model \
                    or type(self._model.evaluation_count) is not int \
                    or self._model.evaluation_count != self._initial_count \
                    or state["entries"][name] != 1:
                self._deny(state, "public serial receiver/wrapper/reentry denied")
            self._same(state, args, parent.f_locals, ((key, key) for key in
                       ("receptor_xyz_nm", "ligand_xyz_nm", "ligand_parameters", "binding")))
            state["public_frame"] = frame
            return
        if name == "reserve":
            if parent is not state.get("public_frame"):
                self._deny(state, "serial reserve lacks the exact public frame")
            return super()._python_entry(state, frame, rule)
        if name == "cached._evaluate":
            index = state["reserve_return"]
            if parent is not state.get("public_frame") or args.get("self") is not self._model \
                    or state["entries"][name] != 1 or type(index) is not int \
                    or index != self._initial_count + 1 or type(args.get("index")) is not int \
                    or args["index"] != index or type(self._model.evaluation_count) is not int \
                    or self._model.evaluation_count != index:
                self._deny(state, "private serial receiver/parent/successful reservation denied")
            self._same(state, args, parent.f_locals, ((key, key) for key in
                       ("receptor_xyz_nm", "ligand_xyz_nm", "ligand_parameters", "binding")))
            state["private_frame"] = frame
            self._private_started = True
            return
        if name in ("core.evaluate", "core._evaluate", "core.prepare", "cached.prepare",
                    "backward", "tensor.backward"):
            self._deny(state, "serial raw evaluator/prepare/backward denied: " + name)
        private = self._private(state, frame)
        local = private.f_locals
        if local.get("self") is not self._model or local.get("spec") is not self._model._spec \
                or local.get("parent") is not self._model._parent:
            self._deny(state, "serial private model/spec/parent graph changed")
        if "spec" in args and args["spec"] is not self._model._spec:
            self._deny(state, "serial spec identity denied")
        if name in ("bonded", "receptor_pairs", "cross"):
            if parent is not private:
                self._deny(state, "serial root kernel must enter from the exact private frame")
            common = (("sums", "sums"),)
            if name == "cross":
                pairs = common + (("receptor", "receptor"), ("ligand", "ligand"),
                        ("lp", "ligand_atoms"), ("receptor_force", "cross_force"),
                        ("ligand_force", "ligand_force"), ("parent", "parent"))
            else:
                pairs = common + (("xyz", "receptor"), ("force", "internal_force"), ("completed", "completed"))
                if name == "bonded":
                    if args.get("parent_rows") is not self._model._variable_bonded:
                        self._deny(state, "serial bonded partition identity denied")
                else:
                    pairs += (("parent", "parent"), ("pairs", "pairs"))
            self._same(state, args, local, pairs)
            return
        parents = {"local_bonded": "bonded", "pair_parameters": "receptor_pairs",
                   "core.bonded": "local_bonded", "core.pair": "local_pair"}
        if name in parents:
            if not self._matches(parent, parents[name]):
                self._deny(state, "serial nested kernel parent denied: " + name)
            previous = parent.f_locals
            if name == "local_bonded":
                pairs = (("xyz", "xyz"), ("force", "force"), ("rows", "chunk"))
                if args.get("energy") is not local["sums"][previous["component"]]:
                    self._deny(state, "serial bonded sum identity denied")
            elif name == "pair_parameters":
                pairs = (("parent", "parent"),)
            elif name == "core.bonded":
                pairs = (("rows", "mapped"), ("xyz", "local_xyz"), ("force", "local_force"), ("energy", "energy"))
            else:
                pairs = (("left_xyz", "local_left"), ("right_xyz", "local_right"),
                         ("parameters", "selected"), ("left_force", "lf"), ("right_force", "rf"),
                         ("lj_energy", "lj_energy"), ("q_energy", "q_energy"))
            self._same(state, args, previous, pairs)
        elif name == "local_pair":
            if self._matches(parent, "cross"):
                previous = parent.f_locals
                pairs = (("left_xyz", "receptor"), ("right_xyz", "ligand"),
                         ("left_force", "receptor_force"), ("right_force", "ligand_force"))
                energies = ("cross_lennard_jones", "cross_coulomb")
            else:
                flush_codes = tuple(code for code in self._by_name["receptor_pairs"].code.co_consts
                                    if type(code) is CodeType and code.co_name == "flush")
                if not any(parent.f_code is code for code in flush_codes) \
                        or not self._matches(parent.f_back, "receptor_pairs") \
                        or parent.f_globals is not rule.globals or parent.f_builtins is not rule.builtins:
                    self._deny(state, "serial pair chunk flush/cross ancestry denied")
                previous = parent.f_locals
                pairs = (("left_xyz", "xyz"), ("right_xyz", "xyz"),
                         ("left_force", "force"), ("right_force", "force"))
                energies = ("receptor_lennard_jones", "receptor_coulomb")
            pairs += (("left_indices", "left"), ("right_indices", "right"), ("parameters", "parameters"))
            self._same(state, args, previous, pairs)
            if args.get("lj_energy") is not local["sums"][energies[0]] \
                    or args.get("q_energy") is not local["sums"][energies[1]]:
                self._deny(state, "serial pair sum identity denied")
        elif name in ("subset", "scatter"):
            if not (self._matches(parent, "local_pair") or self._matches(parent, "local_bonded")):
                self._deny(state, "serial subset/scatter parent denied")
            previous = parent.f_locals
            origins = ("left_xyz", "right_xyz") if self._matches(parent, "local_pair") else ("xyz",)
            if name == "subset":
                if not any(args.get("xyz") is previous.get(key) for key in origins):
                    self._deny(state, "serial subset input identity denied")
            else:
                origins = ("left_force", "right_force") if self._matches(parent, "local_pair") else ("force",)
                if not any(args.get("force") is previous.get(key) for key in origins):
                    self._deny(state, "serial scatter buffer identity denied")
        elif name == "ordinary":
            if not (self._matches(parent, "pair_parameters") or self._matches(parent, "cross")):
                self._deny(state, "serial pair parameter parent denied")
        elif name == "grad":
            previous = parent.f_locals
            if self._matches(parent, "core.bonded"):
                valid = args.get("outputs") is previous.get("total") and args.get("inputs") is previous.get("local")
            elif self._matches(parent, "core.pair"):
                inputs = args.get("inputs")
                valid = args.get("outputs") is previous.get("total") and type(inputs) is tuple \
                    and len(inputs) == 2 and inputs[0] is previous.get("left") and inputs[1] is previous.get("right")
            else:
                valid = False
            if not valid or args.get("create_graph") is not False or args.get("retain_graph") is not False:
                self._deny(state, "serial grad arguments/kernel ancestry denied")
        elif name == "engine":
            if not self._ancestor(frame, ("grad",)):
                self._deny(state, "serial engine lacks admitted grad ancestry")
        else:
            self._deny(state, "unassigned serial raw body denied: " + name)

    def _profile(self, frame, event, arg):
        state = self._local.state
        if event == "c_call" and type(arg) is BuiltinFunctionType \
                and type(arg.__self__) is type(self._engine) and arg.__name__ == "run_backward":
            self._selected()
            if state["role"] != "owner_C" or arg.__self__ is not self._engine or self._failed \
                    or threading.get_ident() != self._owner_tid or not self._ancestor(frame, ("grad",)):
                self._deny(state, "serial raw C run_backward denied")
            self._private(state, frame)
            self._native()
            state["entries"]["C.run_backward"] = state["entries"].get("C.run_backward", 0) + 1
            return
        super()._profile(frame, event, arg)
        if event == "return" and frame is state.get("private_frame"):
            self._private_return = arg
        elif event == "return" and frame is state.get("public_frame"):
            self._public_return = arg

    def require_complete(self, result):
        _need(not self._failed and self._reserved == 1 and self._acknowledged and self._private_started,
              "serial guard requires successful exact reserve and private entry")
        _need(type(result) is self._backend.core.ReceptorCrossEvaluation
              and result is self._public_return and result is self._private_return
              and type(result.evaluation_index) is int and result.evaluation_index == self._initial_count + 1,
              "serial result class/identity/index acknowledgment denied")
        rows = self.receipts()
        _need({row["role"] for row in rows} == {"setup", "owner_C"}
              and all(row["status"] == "COMPLETE" for row in rows), "complete serial binding and owner receipts required")


class GuardedSerialCached:
    """Explicit generated-only wrapper; original opt_in(1) is unchanged.

    Cooperative CPU1 token is not physical authority. Any failed or completed
    attempt is terminal for this wrapper; a new admitted owner is not created.
    """

    __slots__ = ("_backend", "_model", "_pool", "_state_function", "_state", "_initial_count",
                 "_pool_hold", "_pool_hold_code", "_pool_raw", "_pool_raw_code", "_members",
                 "_pool_closure", "_lock", "_terminal", "_last", "_guard", "_guard_identity")

    def __setattr__(self, name, value):
        raise AttributeError("serial execution binding is immutable")

    def __delattr__(self, name):
        raise AttributeError("serial execution binding is immutable")

    def __init__(self, model, cpu_pool, *, backend, guard=None):
        environment = type(backend).verify.__globals__
        _need(type(backend) is environment["BackendBinding"], "exact frozen source backend binding required")
        backend.verify(model)
        _need(type(cpu_pool) is environment["CpuTokenPool"] and cpu_pool.pid == os.getpid(),
              "exact current-process cooperative CPU pool required")
        for name, value in (("_backend", backend), ("_model", model), ("_pool", cpu_pool),
                            ("_state_function", environment["_model_binding_state"]),
                            ("_initial_count", model.evaluation_count), ("_lock", threading.Lock()),
                            ("_terminal", False), ("_last", None)):
            object.__setattr__(self, name, value)
        object.__setattr__(self, "_state", self._state_function(model))
        object.__setattr__(self, "_members", (model._counter, model._parent, model._parent._counter, model._spec, model.cache_info))
        _need(type(self._initial_count) is int and self._initial_count >= 0, "exact nonnegative count required")
        object.__setattr__(self, "_pool_hold", type(cpu_pool).hold)
        object.__setattr__(self, "_pool_hold_code", self._pool_hold.__code__)
        object.__setattr__(self, "_pool_raw", self._pool_hold.__wrapped__)
        object.__setattr__(self, "_pool_raw_code", self._pool_raw.__code__)
        object.__setattr__(self, "_pool_closure", tuple((cell, cell.cell_contents) for cell in self._pool_hold.__closure__))
        object.__setattr__(self, "_guard", SerialBoundaryGuard(backend, model) if guard is None else guard)
        _need(type(self._guard) is SerialBoundaryGuard, "supplied serial guard cannot be bypassed")
        object.__setattr__(self, "_guard_identity", self._guard)
        _need(self._guard._backend is backend and self._guard._model is model
              and self._guard._algorithm is backend.cached.CachedReceptorModel._evaluate
              and self._guard._owner_evaluate is backend.cached.CachedReceptorModel.evaluate,
              "supplied serial guard must bind the exact model/body graph")
        self._guard.bind_wrapper(self)
        with self._guard.context("setup"):
            self._verify()

    def _verify(self, *, backend_verified=False):
        _need(self._guard is self._guard_identity and self._guard._backend is self._backend
              and self._guard._model is self._model, "supplied serial guard binding changed")
        if not backend_verified:
            self._backend.verify(self._model)
        current = (self._model._counter, self._model._parent, self._model._parent._counter,
                   self._model._spec, self._model.cache_info)
        _need(all(left is right for left, right in zip(current, self._members)),
              "serial receiver/member graph changed")
        _need(self._state_function(self._model) == self._state, "serial model/spec/cache content changed after bind")
        _need(type(self._pool).hold is self._pool_hold and self._pool_hold.__code__ is self._pool_hold_code
              and self._pool_hold.__wrapped__ is self._pool_raw and self._pool_raw.__code__ is self._pool_raw_code,
              "cooperative CPU hold body changed")
        _need(len(self._pool_hold.__closure__) == len(self._pool_closure)
              and all(cell is original and cell.cell_contents is value
                      for cell, (original, value) in zip(self._pool_hold.__closure__, self._pool_closure)),
              "cooperative CPU hold decorator closure changed")
        count = self._model.evaluation_count
        _need(type(count) is int and self._initial_count <= count <= self._initial_count + 1,
              "serial count role/highwater changed")

    @property
    def last_execution(self):
        return copy.deepcopy(self._last)

    @property
    def guard(self):
        return self._guard

    def evaluate(self, receptor_xyz_nm, ligand_xyz_nm, ligand_parameters, *, binding):
        with self._lock:
            _need(not self._terminal, "terminal serial wrapper cannot be reused")
            object.__setattr__(self, "_terminal", True)
        token, result, error = None, None, None
        operation_error, cpu_close_error, observation_error = None, None, None
        try:
            # Check the selected hold body/decorator before entering it. Full
            # backend/native/selected E/F checks follow at context preflight.
            self._verify(backend_verified=True)
            token_context = self._pool.hold(1)
            token = token_context.__enter__()
            try:
                with self._guard.context("owner_C"):
                    result = self._model.evaluate(receptor_xyz_nm, ligand_xyz_nm, ligand_parameters, binding=binding)
                self._guard.require_complete(result)
            except BaseException as caught:
                operation_error = caught
            finally:
                try:
                    token_context.__exit__(type(operation_error) if operation_error is not None else None,
                                           operation_error, operation_error.__traceback__ if operation_error is not None else None)
                except BaseException as caught:
                    cpu_close_error = caught
            if operation_error is not None:
                if cpu_close_error is not None:
                    raise operation_error from cpu_close_error
                raise operation_error
            if cpu_close_error is not None:
                raise cpu_close_error
            self._verify()
            return result
        except BaseException as caught:
            error = caught
            self._guard_identity._failed = True
            raise
        finally:
            try:
                index = self._model.evaluation_count
                _need(type(index) is int and index >= 0, "final count observation requires exact nonnegative int")
            except BaseException as caught:
                index, observation_error = None, caught
                self._guard_identity._failed = True
            reserved = type(index) is int and index > self._initial_count
            object.__setattr__(self, "_last", {"schema": "generated_serial_cached_guard_execution/1",
                          "status": "COMPLETE" if error is None and observation_error is None else "UNKNOWN_FAILED_RESERVED" if reserved else "UNKNOWN_COUNT_OBSERVATION_FAILED" if observation_error is not None else "REFUSED_OR_FAILED_UNRESERVED",
                          "initial_count": self._initial_count, "observed_count": index,
                          "reserve_attempted": bool(self._guard_identity._reserved),
                          "reserve_successfully_acknowledged": self._guard_identity._acknowledged,
                          "cpu_reservation": copy.deepcopy(token), "guard_receipts": self._guard_identity.receipts(),
                          "error": _detail(error), "operation_error": _detail(operation_error),
                          "cpu_close_error": _detail(cpu_close_error), "count_observation_error": _detail(observation_error),
                          "retry_allowed": False, "physical_launch_allowed": False})
            if error is None and observation_error is not None:
                raise observation_error
