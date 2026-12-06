"""Unapplied saved185 diagnostic source seam and fake-only gate support.

Actual capability issuance is blocked. Generated capabilities bind only exact
generated marker models. No installed molecular imports, original data/ledger/
lease access, normal admission changes or physics bodies are provided here.
"""
from __future__ import annotations

import ast
import copy
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import threading
import sys
from types import FunctionType
from tools import ligand_cpu_generated_semantic_claim as semantic

PURPOSE = semantic.PURPOSE
KEY_ROLES = semantic.KEY_ROLES
LIGAND_SLOTS = ((1, 1), (2, 3))
_MINTED_CAPABILITIES = {}
_MINTED_TICKETS = {}


class DiagnosticRefusal(RuntimeError):
    pass


class PhysicalCapabilityIssuerBlocked(DiagnosticRefusal):
    pass


def _need(value, message):
    if not value:
        raise DiagnosticRefusal(message)


def _hash(value):
    _need(type(value) is str and len(value) == 64 and all(char in "0123456789abcdef" for char in value),
          "exact lower SHA256 role required")


def _wire(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _rows_hex(rows):
    _need(type(rows) is tuple and 1 <= len(rows) <= 256, "immutable generated input rows required")
    result = []
    for row in rows:
        _need(type(row) is tuple and len(row) == 3 and all(type(value) is float and math.isfinite(value) for value in row),
              "exact finite binary64 generated rows required")
        result.append(tuple(value.hex() for value in row))
    return tuple(result)


@dataclass(frozen=True, slots=True)
class DiagnosticBinding:
    immutable_input_sha256: str
    original_six_keys: tuple
    original_evaluated_angstrom_key: str
    original_coordinates_nm_hex: tuple
    immutable_input_recipe_bytes: bytes = b""
    original_accepted_native_index: int = 185
    purpose: str = PURPOSE

    def document(self):
        _need(type(self) is DiagnosticBinding and type(self.original_accepted_native_index) is int
              and self.original_accepted_native_index == 185 and type(self.purpose) is str and self.purpose == PURPOSE,
              "fixed saved185 diagnostic purpose/index required")
        _hash(self.immutable_input_sha256); _hash(self.original_evaluated_angstrom_key)
        _need(type(self.immutable_input_recipe_bytes) is bytes, "separate software-independent generated input recipe bytes required")
        recipe = semantic.immutable_generated_input(semantic.decode(self.immutable_input_recipe_bytes))
        _need(semantic.sha(semantic.wire(recipe)) == self.immutable_input_sha256,
              "immutable input digest must bind physical data-byte recipe, not software/campaign revisions")
        _need(type(self.original_six_keys) is tuple and len(self.original_six_keys) == 6, "exact six original roles required")
        for expected, item in zip(KEY_ROLES, self.original_six_keys):
            _need(type(item) is tuple and len(item) == 2 and type(item[0]) is str and item[0] == expected,
                  "original key roster/order differs")
            _hash(item[1])
        rows = self.original_coordinates_nm_hex
        _need(type(rows) is tuple and 1 <= len(rows) <= 256, "immutable original input hex rows required")
        for row in rows:
            _need(type(row) is tuple and len(row) == 3 and all(type(value) is str for value in row), "hex row role differs")
            for value in row:
                _need(math.isfinite(float.fromhex(value)) and float.fromhex(value).hex() == value, "canonical finite binary64 hex required")
        _need(tuple(tuple(row) for row in recipe["ligand_nm_hex"]) == rows, "recipe and original ligand bits differ")
        return dict(input_sha256=self.immutable_input_sha256, original_six_keys=self.original_six_keys,
                    original_evaluated_angstrom_key=self.original_evaluated_angstrom_key,
                    original_coordinates_nm_hex=rows, original_accepted_native_index=185, purpose=PURPOSE)


class ActualDiagnosticCapability:
    def __new__(cls, *args, **kwargs):
        raise PhysicalCapabilityIssuerBlocked("actual diagnostic capability issuer is unissued")


def issue_physical_diagnostic_capability(*args, **kwargs):
    """No original owner/context/lease/registry/model is inspected."""
    raise PhysicalCapabilityIssuerBlocked("actual original-owner/lease/admission/budget proofs are missing; issuer blocked")


class GeneratedClaimStore:
    """Adapter to existing semantic claim; only private slot/failure records added."""

    def __init__(self, directory):
        self.directory = Path(directory)
        _need(self.directory.is_absolute() and self.directory.parent == Path("/tmp")
              and self.directory.name.startswith("generated-diagnostic-admission-")
              and self.directory.resolve(strict=True) == self.directory and not self.directory.is_symlink(),
              "only existing generated /tmp claim root allowed")
        self._pid = os.getpid()

    def acquire(self, binding, routing):
        claim = semantic.GeneratedSemanticCampaignClaim(str(self.directory),
            original_six_fake_keys=dict(binding.original_six_keys),
            immutable_input=semantic.decode(binding.immutable_input_recipe_bytes), routing_metadata=routing)
        return claim.acquire()

    def create(self, name, document):
        _need(os.getpid() == self._pid and type(name) is str and all(char in "0123456789abcdef-." for char in name),
              "generated claim identity/process differs")
        raw = _wire(document)
        try:
            fd = os.open(self.directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        except FileExistsError as caught:
            raise DiagnosticRefusal("permanent purpose/slot claim already exists; no retry or revision fallback") from caught
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw); handle.flush(); os.fsync(handle.fileno())
        descriptor = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


class _PrivateAccounting:
    def __init__(self):
        self.lock = threading.Lock()
        self.count, self.in_progress = 0, False
        self.seen, self.evaluated_seen, self.reservations = set(), set(), set()
        self.attempts, self.recoveries = [], {}


def _normal_state(model):
    ledger = model._ledger
    _need(type(ledger.count) is int and ledger.count >= 0 and type(ledger.in_progress) is bool,
          "normal generated count/reentrancy exact roles changed")
    return (ledger, ledger.count, frozenset(ledger.seen), frozenset(ledger.evaluated_seen),
            frozenset(ledger.reservations), copy.deepcopy(ledger.attempts), dict(ledger.recoveries), ledger.in_progress,
            _wire(model._marker_identity))


def _generated_model_role(model):
    cls = type(model)
    function = vars(cls).get("evaluate")
    _need(type(function) is FunctionType and type(function.__globals__.get("__name__")) is str
          and function.__globals__["__name__"] == "_generated_internal_marker_only"
          and function.__globals__.get("GeneratedPreparedInternalControl") is cls
          and type(cls.__name__) is str and cls.__name__ == "GeneratedPreparedInternalControl",
          "fake capability cannot authorize or read an actual model")
    return function


class GeneratedFixtureCapability:
    __slots__ = ("_binding", "_wire", "_models", "_public", "_normal", "_store", "_scope", "_accounting",
                 "_claim_receipt", "_seams", "_ticket", "_failure_metadata_error", "_pid", "_tid", "_failed", "_next", "_active", "_lock")

    def __new__(cls, *args, **kwargs):
        raise DiagnosticRefusal("only explicit generated fixture issuer constructs fake capability")

    def __setattr__(self, name, value):
        raise AttributeError("opaque generated fixture capability")


def issue_generated_fixture_capability(models, binding, store, *, approved_budget=2,
                                       request_sha256="0" * 64, software_sha256="0" * 64, output_label="generated"):
    _need(type(models) is tuple and len(models) == 2 and type(binding) is DiagnosticBinding
          and type(store) is GeneratedClaimStore and type(approved_budget) is int and approved_budget == 2,
          "exact fake model roster/new fake approved budget2 required")
    document = binding.document(); _hash(request_sha256); _hash(software_sha256)
    _need(type(output_label) is str, "generated output label required")
    functions, seams = [], []
    for model in models:
        function = _generated_model_role(model)
        functions.append((function, function.__code__))
        fixture = function.__globals__.get("_fixture")
        _need(fixture is not None and fixture.model is model
              and _rows_hex(fixture.xyz) == binding.original_coordinates_nm_hex
              and fixture.nm_key == binding.original_six_keys[0][1]
              and fixture.A_key == binding.original_evaluated_angstrom_key,
              "fake source input nm/Angstrom views differ from fixed generated fixture")
        _need(fixture.original_six_fake_keys == binding.original_six_keys
              and fixture.immutable_input_recipe_bytes == binding.immutable_input_recipe_bytes,
              "generated immutable source recipe/six keys cannot be relabeled")
        entry, helper = vars(type(model)).get("evaluate_diagnostic"), vars(type(model)).get("_evaluate_diagnostic_reserved")
        _need(type(entry) is FunctionType and type(helper) is FunctionType
              and entry.__globals__ is function.__globals__ and helper.__globals__ is function.__globals__,
              "exact generated unapplied diagnostic seam required")
        seams.append(((entry, entry.__code__), (helper, helper.__code__)))
    # Scope purpose and original input/keys exclude profile/output/request/
    # software variants; a new capability can never reopen the same purpose.
    claim_receipt = store.acquire(binding, dict(output=output_label, request_sha256=request_sha256,
                                               software_sha256=software_sha256, budget_declaration="FAKE_ONLY_NEW_PRIVATE_L2"))
    scope = claim_receipt.semantic_campaign_sha256
    result = object.__new__(GeneratedFixtureCapability)
    values = dict(_binding=binding, _wire=_wire(document), _models=models, _public=tuple(functions),
                  _normal=tuple(_normal_state(model) for model in models), _store=store, _scope=scope,
                  _claim_receipt=claim_receipt,
                  _accounting=_PrivateAccounting(), _pid=os.getpid(), _tid=threading.get_ident(),
                  _seams=tuple(seams), _ticket=None, _failure_metadata_error=None,
                  _failed=False, _next=0, _active=False, _lock=threading.Lock())
    for name, value in values.items():
        object.__setattr__(result, name, value)
    fields = ("_binding", "_wire", "_models", "_public", "_normal", "_store", "_scope", "_accounting", "_seams", "_claim_receipt")
    _MINTED_CAPABILITIES[id(result)] = (result, tuple((field, getattr(result, field)) for field in fields))
    return result


def _generated_admission(model, xyz_nm, *, expected_coordinate_key, reservation_sha256,
                         capability, binding, profile_threads, slot_ordinal):
    if type(capability) is ActualDiagnosticCapability:
        raise PhysicalCapabilityIssuerBlocked("actual capability validation/issuer remains blocked")
    _need(type(capability) is GeneratedFixtureCapability and type(binding) is DiagnosticBinding,
          "new opaque capability is required; JSON/marker flags confer no actual rights")
    cap = capability
    issued = _MINTED_CAPABILITIES.get(id(cap))
    _need(issued is not None and issued[0] is cap
          and all(getattr(cap, field) is value for field, value in issued[1]),
          "exact minted fake capability and captured ownership required")
    _generated_model_role(model)
    _need(type(profile_threads) is int and type(slot_ordinal) is int
          and (profile_threads, slot_ordinal) in LIGAND_SLOTS, "exact ligand profile/ordinal role required")
    role = LIGAND_SLOTS.index((profile_threads, slot_ordinal))
    _need(os.getpid() == cap._pid and threading.get_ident() == cap._tid and not cap._failed,
          "failed/foreign capability cannot resume/retry")
    _need(model is cap._models[role] and type(model) is type(cap._models[role]), "fake capability model/profile binding differs")
    function, code = cap._public[role]
    _need(vars(type(model)).get("evaluate") is function and function.__code__ is code,
          "normal source callable identity changed")
    (entry, entry_code), (helper, helper_code) = cap._seams[role]
    owner = sys._getframe(1).f_back
    _need(vars(type(model)).get("evaluate_diagnostic") is entry and entry.__code__ is entry_code
          and vars(type(model)).get("_evaluate_diagnostic_reserved") is helper and helper.__code__ is helper_code
          and owner is not None and owner.f_code is entry_code and owner.f_globals is entry.__globals__
          and owner.f_builtins is entry.__builtins__ and owner.f_locals.get("self") is model,
          "diagnostic source entry/helper/caller identity differs")
    _need(_wire(binding.document()) == cap._wire and binding is cap._binding,
          "original purpose/input/six keys changed")
    _need(_rows_hex(xyz_nm) == binding.original_coordinates_nm_hex
          and type(expected_coordinate_key) is str and expected_coordinate_key == binding.original_six_keys[0][1],
          "diagnostic cannot substitute coordinates or original nm key")
    _hash(reservation_sha256)
    _need(_normal_state(model) == cap._normal[role], "normal ledger/counter/exclusions changed")
    with cap._lock:
        _need(not cap._active and cap._next == role, "exact single private slot order; no reentry/retry")
        object.__setattr__(cap, "_active", True)
        ticket = _Ticket(cap, model, role, reservation_sha256)
        object.__setattr__(cap, "_ticket", ticket)
        _MINTED_TICKETS[id(ticket)] = ticket
    return ticket


def _terminal_failure(cap, caught):
    previous = cap._failed
    object.__setattr__(cap, "_failed", True)
    object.__setattr__(cap, "_active", False)
    if not previous:
        try:
            cap._store.create(cap._scope + ".f", dict(schema="generated_diagnostic_permanent_failure/1",
                failure_type=type(caught).__name__, message=str(caught)[:2048], fake_only=True,
                retry_allowed=False, physical_launch_allowed=False))
        except BaseException as metadata_error:
            object.__setattr__(cap, "_failure_metadata_error", dict(type=type(metadata_error).__name__, message=str(metadata_error)[:2048]))


def diagnostic_admission(model, xyz_nm, *, expected_coordinate_key, reservation_sha256,
                         capability, binding, profile_threads, slot_ordinal):
    try:
        return _generated_admission(model, xyz_nm, expected_coordinate_key=expected_coordinate_key,
            reservation_sha256=reservation_sha256, capability=capability, binding=binding,
            profile_threads=profile_threads, slot_ordinal=slot_ordinal)
    except BaseException as caught:
        issued = _MINTED_CAPABILITIES.get(id(capability))
        if type(capability) is GeneratedFixtureCapability and issued is not None and issued[0] is capability:
            _terminal_failure(capability, caught)
        raise


def diagnostic_reserved_gate(model, ticket, ledger, index, attempt):
    _need(type(ticket) is _Ticket and type(ticket.cap) is GeneratedFixtureCapability,
          "private reserved source body requires exact generated ticket")
    _need(_MINTED_TICKETS.get(id(ticket)) is ticket, "private source body requires actually minted ticket")
    cap = ticket.cap
    issued = _MINTED_CAPABILITIES.get(id(cap))
    _need(issued is not None and issued[0] is cap and all(getattr(cap, field) is value for field, value in issued[1]),
          "private source body requires captured minted ownership")
    _generated_model_role(model)
    _need(cap._ticket is ticket and cap._active and not cap._failed and ticket._reserved and not ticket._closed
          and model is cap._models[ticket.role] and ledger is cap._accounting
          and type(index) is int and index == ticket.role + 1 and ledger.count == index
          and ledger.attempts[-1] is attempt and attempt["status"] == "PENDING",
          "private diagnostic ownership/accounting graph differs")
    (entry, entry_code), (helper, helper_code) = cap._seams[ticket.role]
    caller = sys._getframe(1)
    owner = caller.f_back
    _need(entry.__code__ is entry_code and helper.__code__ is helper_code
          and vars(type(model)).get("evaluate_diagnostic") is entry
          and vars(type(model)).get("_evaluate_diagnostic_reserved") is helper
          and caller.f_code is helper_code and caller.f_globals is helper.__globals__
          and owner is not None and owner.f_code is entry_code and owner.f_globals is entry.__globals__
          and owner.f_locals.get("self") is model and owner.f_locals.get("ticket") is ticket,
          "private diagnostic source caller/body identity differs")


class _Ticket:
    def __init__(self, capability, model, role, reservation):
        self.cap, self.model, self.role, self.reservation = capability, model, role, reservation
        self._reserved, self._closed = False, False

    def verify_views(self, identity, xyz, angstrom, key, evaluated_key):
        binding = self.cap._binding
        _need(_rows_hex(xyz) == binding.original_coordinates_nm_hex and key == binding.original_six_keys[0][1]
              and evaluated_key == binding.original_evaluated_angstrom_key,
              "original nm/Angstrom views and six keys must stay unchanged")
        _need(type(identity) is dict and type(identity.get("atom_count")) is int and identity["atom_count"] == len(xyz),
              "marker context/input shape differs; actual context qualification remains false")

    def reserve(self, xyz, key, evaluated_key):
        cap = self.cap; ledger = cap._accounting
        _need(not self._reserved and not self._closed and not cap._failed, "private diagnostic ticket cannot be reused")
        cap._store.create(cap._scope + "." + str(self.role + 1),
                          dict(schema="generated_diagnostic_permanent_slot/1", purpose=PURPOSE,
                               original_six_keys=cap._binding.original_six_keys,
                               profile_threads=LIGAND_SLOTS[self.role][0], slot_ordinal=LIGAND_SLOTS[self.role][1],
                               private_evaluation_ordinal=self.role + 1, fake_only=True, physical_launch_allowed=False))
        with ledger.lock:
            _need(type(ledger.count) is int and ledger.count == self.role and ledger.count < 2 and not ledger.in_progress,
                  "distinct private approved accounting count/cap/reentrancy differs")
            ledger.count += 1; index = ledger.count
            ledger.seen.add(key); ledger.evaluated_seen.add(evaluated_key); ledger.reservations.add(self.reservation)
            attempt = dict(evaluation_index=index, coordinate_key=key,
                           evaluated_coordinates_angstrom_sha256=evaluated_key, reservation_sha256=self.reservation,
                           status="PENDING", provider_entered=False, provider_returned=False)
            ledger.attempts.append(attempt); ledger.in_progress = True
        self._reserved = True
        return ledger, index, attempt

    def fail(self, caught):
        _terminal_failure(self.cap, caught)
        self._closed = True

    def complete(self, observation):
        cap = self.cap
        _need(self._reserved and not self._closed and not cap._failed
              and cap._accounting.attempts[-1]["status"] == "COMPLETE"
              and _normal_state(self.model) == cap._normal[self.role],
              "diagnostic completion/normal preservation differs")
        object.__setattr__(cap, "_next", self.role + 1)
        object.__setattr__(cap, "_active", False)
        self._closed = True
        return DiagnosticEnvelope(self.role + 1, LIGAND_SLOTS[self.role], cap._binding, observation)


@dataclass(frozen=True, slots=True)
class DiagnosticEnvelope:
    private_evaluation_ordinal: int
    profile_slot: tuple
    binding: DiagnosticBinding
    _observation: object

    def to_document(self):
        return dict(schema="generated_saved185_supported_diagnostic_envelope/1", purpose=PURPOSE,
                    original_accepted_native_index=185, normal_evaluation_index=None,
                    private_evaluation_ordinal=self.private_evaluation_ordinal,
                    profile_threads=self.profile_slot[0], slot_ordinal=self.profile_slot[1],
                    immutable_input_sha256=self.binding.immutable_input_sha256,
                    original_six_keys=self.binding.original_six_keys, accounting="PRIVATE_DIAGNOSTIC",
                    normal_history_update_allowed=False, actual_capability=False,
                    actual_context_capture_composer_qualified=False, physical_launch_allowed=False, real_EF=0)

    def as_normal_receipt(self):
        raise DiagnosticRefusal("private diagnostic ordinal cannot become normal index186 or normal history/receipt")


_ENTRY = '''
def evaluate_diagnostic(self, xyz_nm, *, expected_coordinate_key, reservation_sha256,
                        diagnostic_capability, diagnostic_binding, profile_threads, slot_ordinal):
    ticket = _diagnostic_admission(self, xyz_nm, expected_coordinate_key=expected_coordinate_key,
        reservation_sha256=reservation_sha256, capability=diagnostic_capability, binding=diagnostic_binding,
        profile_threads=profile_threads, slot_ordinal=slot_ordinal)
    try:
        identity = self._context()
        key = _digest(expected_coordinate_key, "expected coordinate key")
        reservation = _digest(reservation_sha256, "reservation")
        xyz = _rows(xyz_nm, identity["atom_count"], "nm coordinates")
        _require(coordinates_key(xyz, frame_id=identity["frame_id"]) == key, "expected nm coordinate key differs")
        angstrom = tuple(tuple(_number(v*10.0, "evaluated Angstrom coordinate") for v in row) for row in xyz)
        evaluated_key = _evaluated_coordinate_key(angstrom)
        _require(not torch.is_inference_mode_enabled(), "inference_mode is unsupported")
        ticket.verify_views(identity, xyz, angstrom, key, evaluated_key)
        ledger, index, attempt = ticket.reserve(xyz, key, evaluated_key)
        observation = self._evaluate_diagnostic_reserved(ticket, identity, xyz, angstrom, key, reservation, ledger, index, attempt)
        return ticket.complete(observation)
    except BaseException as caught:
        ticket.fail(caught)
        raise
'''


def append_diagnostic_seam(class_node):
    """Pure AST addon: normal evaluate unchanged, original reserved Try reused."""
    _need(isinstance(class_node, ast.ClassDef), "source class AST required")
    output = copy.deepcopy(class_node)
    methods = [node for node in output.body if isinstance(node, ast.FunctionDef) and node.name == "evaluate"]
    _need(len(methods) == 1 and not any(isinstance(node, ast.FunctionDef) and node.name in
          ("evaluate_diagnostic", "_evaluate_diagnostic_reserved") for node in output.body), "unique original/addon symbols required")
    normal = methods[0]; before = ast.dump(normal, include_attributes=True)
    reserved = [node for node in normal.body if isinstance(node, ast.Try)]
    _need(len(reserved) == 1, "unique original reserved try AST required")
    helper = ast.parse("def _evaluate_diagnostic_reserved(self, diagnostic_ticket, identity, xyz, angstrom, key, reservation, ledger, index, attempt):\n    _diagnostic_reserved_gate(self, diagnostic_ticket, ledger, index, attempt)\n").body[0]
    helper.body.append(copy.deepcopy(reserved[0]))
    output.body.extend((ast.parse(_ENTRY).body[0], helper))
    ast.fix_missing_locations(output)
    _need(ast.dump(normal, include_attributes=True) == before, "normal evaluate AST changed")
    return output


def append_supported_module(module_node):
    """Construct an unapplied source module AST; never execute its imports."""
    _need(isinstance(module_node, ast.Module), "source module AST required")
    result = copy.deepcopy(module_node)
    indices = [index for index, node in enumerate(result.body)
               if isinstance(node, ast.ClassDef) and node.name == "PreparedLigandInternalModel"]
    _need(len(indices) == 1, "one exact original prepared-model source class required")
    index = indices[0]
    result.body[index] = append_diagnostic_seam(result.body[index])
    dependency = ast.parse("from .ligand_supported_diagnostic_admission_v1 import diagnostic_admission as _diagnostic_admission, diagnostic_reserved_gate as _diagnostic_reserved_gate\n").body[0]
    result.body.insert(index, dependency)
    return ast.fix_missing_locations(result)
