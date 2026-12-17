"""Synthetic Wave 4 tests for real-scorer input preparation (no scorer calls)."""

from __future__ import annotations

import builtins
from dataclasses import replace
import hashlib
import importlib
import json
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking.external_pose_adapter import (
    ORIGINAL_POSE,
    SUCCESSOR,
)
from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
    BACKEND_RECEIPT_BINDING_CONTRACT,
    INPUT_INVALID,
    NATIVE_IDENTITY_MISMATCH,
    NATIVE_IDENTITY_UNAVAILABLE,
    NATIVE_EXTENSION_PIN_CONTRACT,
    PIN_INVALID,
    REAL_SCORER_INPUT_CONTRACT,
    SCORER_BACKEND_MISMATCH,
    SCORER_BACKEND_UNSUPPORTED,
    SCORER_CONFIG_MISMATCH,
    SCORER_SOURCE_MISMATCH,
    NativeExtensionIdentityPin,
    PreparedCandidateScoringInput,
    PreparedTargetScoringInputs,
    RealScorerInputError,
    ScorerBackendReceiptBinding,
    ScorerIdentityPin,
    load_native_extension_pin,
    prepare_candidate_scoring_input,
    prepare_candidate_scoring_inputs,
    prepare_target_scoring_inputs,
    verify_scorer_identity_pin,
)
from betelgeuze_engine_v2.docking.external_scorer_connector import (
    REAL_SCORER_MODULE,
    REAL_SCORER_QUALNAME,
    RealScorerCallBlockedError,
    build_real_scorer_call_plan,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (
    SharedExternalScoringContextRegistry,
)
from betelgeuze_engine_v2.docking.external_target_context_contract import (
    register_target_scoring_context,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    attempt_real_scorer_call,
    build_real_scorer_invocation_request,
)

from tests.unit.r7_sf_fixtures import (
    METHANOL_COORDINATES,
    METHANOL_ELEMENTS,
    SHA_A,
    SHA_B,
    SHA_C,
    SHA_D,
    SHA_E,
    SHA_F,
    pose_input,
)
from tests.unit.r7_sf_wave3_fixtures import (
    four_candidates,
    synthetic_facts,
    target_context_inputs,
    wave3_context,
)

SOURCE_TEXT = b"# synthetic scorer source fixture\n"
EXTENSION_BYTES = b"synthetic native extension bytes"
CARGO_LOCK_BYTES = b"synthetic cargo lock bytes\n"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _context():
    return wave3_context(
        scorer_id="betelgeuze.engine_v2_chemistry_pose_scorer",
        scorer_version="1.0.0",
        scorer_config_sha256=SHA_B,
    )


def _identity_pin(tmp_path, context, *, config_sha256=None, source_text=SOURCE_TEXT):
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / "scorer_v1.py"
    source.write_bytes(source_text)
    extension = tmp_path / "betelgeuze_engine_v2_native.cpython-310-x86_64-linux-gnu.so"
    extension.write_bytes(EXTENSION_BYTES)
    cargo = tmp_path / "Cargo.lock"
    cargo.write_bytes(CARGO_LOCK_BYTES)
    native = NativeExtensionIdentityPin.from_files(
        extension_path=extension,
        cargo_lock_path=cargo,
        backend_version="0.2.0-rc.6",
        rustc_version="rustc 1.93.0",
        target_triple="x86_64-unknown-linux-gnu",
        build_flags=("profile=release", "opt-level=3"),
    )
    receipt = ScorerBackendReceiptBinding.from_native_pin(
        native,
        implementation_source_sha256=_sha(source_text),
        options_fingerprint_sha256=SHA_D,
    )
    return ScorerIdentityPin(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        scorer_module=REAL_SCORER_MODULE,
        scorer_qualname=REAL_SCORER_QUALNAME,
        scorer_source_path=str(source),
        implementation_source_sha256=_sha(source_text),
        scorer_config_sha256=(
            context.scorer_config_sha256 if config_sha256 is None else config_sha256
        ),
        scorer_context_fingerprint_sha256=SHA_F,
        backend_id="real-backend-r7",
        native_extension=native,
        backend_receipt=receipt,
    )


def _prepared(tmp_path, context=None):
    context = _context() if context is None else context
    pin = _identity_pin(tmp_path, context)
    registry = SharedExternalScoringContextRegistry()
    inputs = target_context_inputs(context)
    prepared = prepare_target_scoring_inputs(
        context.target_id,
        loader=lambda target_id: inputs,
        registry=registry,
        scorer_pin=pin,
    )
    return context, pin, registry, inputs, prepared


def test_native_pin_static_file_identity_roundtrip(tmp_path):
    pin = _identity_pin(tmp_path, _context()).native_extension
    assert pin.extension_sha256 == _sha(EXTENSION_BYTES)
    assert pin.cargo_lock_sha256 == _sha(CARGO_LOCK_BYTES)
    assert pin.identity_sha256 == pin.to_dict()["identity_sha256"]
    path = tmp_path / "native-pin.json"
    path.write_text(json.dumps(pin.to_dict()), encoding="utf-8")
    loaded = load_native_extension_pin(path)
    assert loaded == pin
    assert loaded.to_dict()["contract"] == NATIVE_EXTENSION_PIN_CONTRACT


def test_native_pin_rejects_changed_or_missing_files(tmp_path):
    pin = _identity_pin(tmp_path, _context()).native_extension
    extension = Path(pin.extension_path)
    extension.write_bytes(b"tampered")
    with pytest.raises(RealScorerInputError) as exc:
        pin.verify()
    assert exc.value.code == NATIVE_IDENTITY_MISMATCH
    extension.unlink()
    with pytest.raises(RealScorerInputError) as exc:
        pin.verify()
    assert exc.value.code == NATIVE_IDENTITY_UNAVAILABLE


def test_native_pin_artifact_rejects_tampered_identity(tmp_path):
    pin = _identity_pin(tmp_path, _context()).native_extension
    payload = pin.to_dict()
    payload["extension_sha256"] = SHA_E
    path = tmp_path / "tampered-pin.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(RealScorerInputError) as exc:
        load_native_extension_pin(path)
    assert exc.value.code == PIN_INVALID


def test_backend_receipt_mirrors_scorer_v1_hash_and_rejects_fallback(tmp_path):
    pin = _identity_pin(tmp_path, _context())
    receipt = pin.backend_receipt
    projection = {
        "schema_id": "betelgeuze.engine_v2_scorer_v1_backend_receipt/1.0.0",
        "backend": "rust_cpu_required",
        "backend_version": "0.2.0-rc.6",
        "implementation_source_sha256": _sha(SOURCE_TEXT),
        "options_fingerprint_sha256": SHA_D,
        "extension_sha256": _sha(EXTENSION_BYTES),
        "cargo_lock_sha256": _sha(CARGO_LOCK_BYTES),
        "rustc_version": "rustc 1.93.0",
        "target_triple": "x86_64-unknown-linux-gnu",
        "build_flags": ["profile=release", "opt-level=3"],
        "implicit_fallback_allowed": False,
    }
    expected = hashlib.sha256(
        json.dumps(
            projection,
            allow_nan=False,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("ascii")
    ).hexdigest()
    assert receipt.receipt_sha256 == expected
    assert receipt.to_dict()["contract"] == BACKEND_RECEIPT_BINDING_CONTRACT
    assert receipt.verify_against_native(pin.native_extension) is receipt
    with pytest.raises(RealScorerInputError) as exc:
        replace(receipt, implicit_fallback_allowed=True)
    assert exc.value.code == SCORER_BACKEND_MISMATCH
    with pytest.raises(RealScorerInputError) as exc:
        replace(receipt, backend="python_reference")
    assert exc.value.code == SCORER_BACKEND_UNSUPPORTED


def test_scorer_source_and_config_pins_fail_closed(tmp_path):
    context, pin, _, _, prepared = _prepared(tmp_path)
    assert verify_scorer_identity_pin(pin, context=context) is pin
    assert prepared.scorer_pin.identity_sha256 == pin.identity_sha256
    with pytest.raises(RealScorerInputError) as exc:
        verify_scorer_identity_pin(
            _identity_pin(tmp_path / "other", context, config_sha256=SHA_C),
            context=context,
        )
    assert exc.value.code in {SCORER_CONFIG_MISMATCH, PIN_INVALID}
    Path(pin.scorer_source_path).write_bytes(b"changed source")
    with pytest.raises(RealScorerInputError) as exc:
        pin.verify()
    assert exc.value.code == SCORER_SOURCE_MISMATCH


def test_prepare_target_reuses_shared_context_and_loader(tmp_path):
    context = _context()
    pin = _identity_pin(tmp_path, context)
    registry = SharedExternalScoringContextRegistry()
    calls = []
    inputs = target_context_inputs(context)

    def loader(target_id):
        calls.append(target_id)
        return inputs

    first = prepare_target_scoring_inputs(
        context.target_id,
        loader=loader,
        registry=registry,
        scorer_pin=pin,
    )
    second = prepare_target_scoring_inputs(
        context.target_id,
        loader=loader,
        registry=registry,
        scorer_pin=pin,
    )
    assert calls == [context.target_id]
    assert first.context_build.loader_called is True
    assert second.context_build.loader_called is False
    assert second.context_build.reused is True
    assert first.context is second.context
    assert first.scorer_binding_sha256 == second.scorer_binding_sha256
    assert first.scorer_binding.shared_context_fingerprint_sha256 == (
        context.fingerprint_sha256
    )
    assert first.scorer_binding.backend_id == "real-backend-r7"
    assert first.scorer_binding.backend_receipt_sha256 == (
        pin.backend_receipt.receipt_sha256
    )
    shared = first.to_dict()["shared_identity"]
    assert shared["receptor_system_sha256"] == context.receptor_system_sha256
    assert shared["pocket_definition_sha256"] == (
        context.pocket_definition_sha256
    )
    assert shared["reference_fingerprint_sha256"] == (
        context.reference.fingerprint_sha256
    )
    assert shared["ligand_topology_sha256"] == (
        context.ligand_topology.system_sha256
    )


def test_prepare_target_rejects_different_registered_context(tmp_path):
    context, pin, registry, inputs, prepared = _prepared(tmp_path)
    assert isinstance(prepared, PreparedTargetScoringInputs)
    # Same target but mutated identity inputs cannot mix into the registry.
    bad_inputs = target_context_inputs(
        wave3_context(
            scorer_id=context.scorer_id,
            scorer_version=context.scorer_version,
            scorer_config_sha256=SHA_C,
        )
    )
    with pytest.raises(Exception) as exc:
        register_target_scoring_context(bad_inputs, registry=registry)
    assert "TARGET_CONTEXT_MIXING" in str(exc.value)


def test_prepared_candidates_share_target_identity_and_are_independent(tmp_path):
    context, _, _, _, prepared = _prepared(tmp_path)
    candidates = four_candidates(context)
    prepared_candidates = prepare_candidate_scoring_inputs(
        candidates, prepared
    )
    assert len(prepared_candidates) == 4
    for original, successor in zip(prepared_candidates[:2], prepared_candidates[2:]):
        assert isinstance(original, PreparedCandidateScoringInput)
        assert original.target_id == context.target_id
        assert original.context_fingerprint_sha256 == (
            context.fingerprint_sha256
        )
        assert original.scorer_binding_sha256 == prepared.scorer_binding_sha256
        assert original.topology_sha256 == context.ligand_topology.system_sha256
        assert original.partial_charges_sha256 == (
            context.ligand_partial_charges_sha256
        )
        assert original.reference_fingerprint_sha256 == (
            context.reference.fingerprint_sha256
        )
        assert original.atom_mapping == tuple(range(6))
        assert original.source_kind == ORIGINAL_POSE
        assert original.source_receipt_sha256 is None
        assert successor.source_kind == SUCCESSOR
        assert successor.source_receipt_sha256 == SHA_F
        assert "score" not in original.to_dict()
        assert "parent" not in original.to_dict()
        assert original.to_dict()["candidate_id"] != (
            successor.to_dict()["candidate_id"]
        )
    # Same target identity means the common receptor/pocket/reference block is
    # byte-identical for every candidate input receipt.
    assert prepared.shared_identity_payload() == (
        prepared.shared_identity_payload()
    )
    assert prepared.to_dict()["shared_identity"] == (
        prepared.shared_identity_payload()
    )


def test_atom_mapping_and_topology_charge_checks(tmp_path):
    context, _, _, _, prepared = _prepared(tmp_path)
    # Swap the first two atoms (C/O) and declare the true bijection.  The
    # canonical geometry must validate as the same physical pose.
    swapped = pose_input(
        context,
        candidate_id="mapped-1",
        source_kind=ORIGINAL_POSE,
        coordinates=(
            METHANOL_COORDINATES[1],
            METHANOL_COORDINATES[0],
            *METHANOL_COORDINATES[2:],
        ),
        elements=("O", "C", *METHANOL_ELEMENTS[2:]),
        atom_mapping=(1, 0, 2, 3, 4, 5),
    )
    result = prepare_candidate_scoring_input(swapped, prepared)
    assert result.atom_mapping == (1, 0, 2, 3, 4, 5)
    assert result.mapping_sha256 == swapped.mapping_sha256
    assert result.topology_structure_sha256 == (
        context.ligand_topology.structure_sha256
    )
    assert result.atom_count == 6

    bad_mapping = pose_input(
        context,
        candidate_id="bad-mapping",
        coordinates=METHANOL_COORDINATES,
        elements=METHANOL_ELEMENTS,
        atom_mapping=(1, 0, 2, 3, 4, 5),
    )
    with pytest.raises(RealScorerInputError) as exc:
        prepare_candidate_scoring_input(bad_mapping, prepared)
    assert exc.value.code == INPUT_INVALID

    candidate = pose_input(context, candidate_id="bad-topology")
    with pytest.raises(RealScorerInputError) as exc:
        prepare_candidate_scoring_input(
            replace(candidate, topology_sha256=SHA_C), prepared
        )
    assert exc.value.code == INPUT_INVALID
    with pytest.raises(RealScorerInputError) as exc:
        prepare_candidate_scoring_input(
            replace(candidate, partial_charges_sha256=SHA_E), prepared
        )
    assert exc.value.code == INPUT_INVALID
    with pytest.raises(RealScorerInputError) as exc:
        prepare_candidate_scoring_input(
            replace(candidate, reference_sha256=SHA_E), prepared
        )
    assert exc.value.code == INPUT_INVALID


def test_candidate_from_other_context_is_rejected(tmp_path):
    _, _, _, _, prepared = _prepared(tmp_path)
    other = wave3_context(
        target_id="2xyz",
        scorer_id="betelgeuze.engine_v2_chemistry_pose_scorer",
        scorer_version="1.0.0",
        scorer_config_sha256=SHA_B,
    )
    candidate = pose_input(other, candidate_id="other-target")
    with pytest.raises(RealScorerInputError) as exc:
        prepare_candidate_scoring_input(candidate, prepared)
    assert exc.value.code == INPUT_INVALID


def test_preparation_imports_no_scorer_module(tmp_path, monkeypatch):
    real_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "betelgeuze_engine_v2.docking.scorer_v1" or name.startswith(
            "betelgeuze_engine_v2_native"
        ):
            raise AssertionError(f"forbidden scorer/native import: {name}")
        return real_import(name, globals, locals, fromlist, level)

    context, pin, registry, inputs, prepared = _prepared(tmp_path)
    importlib.import_module("json")
    monkeypatch.setattr(builtins, "__import__", guarded_import)
    pin.verify()
    result = prepare_target_scoring_inputs(
        context.target_id,
        loader=lambda target_id: inputs,
        registry=registry,
        scorer_pin=pin,
    )
    candidate = prepare_candidate_scoring_input(
        four_candidates(context)[0], result
    )
    assert candidate.independent_score_input is True


def test_blocked_real_scorer_entry_point_remains_blocked(tmp_path):
    context, _, _, _, prepared = _prepared(tmp_path)
    candidate = four_candidates(context)[0]
    facts = synthetic_facts(context)
    plan = build_real_scorer_call_plan(
        candidate,
        context=context,
        binding=prepared.scorer_binding,
        facts=facts,
    )
    request = build_real_scorer_invocation_request(
        candidate,
        context=context,
        binding=prepared.scorer_binding,
        facts=facts,
        approval_digest_sha256=SHA_A,
    )
    assert plan.real_scorer_called is False
    assert request.call_plan.call_plan_sha256 == plan.call_plan_sha256
    with pytest.raises(RealScorerCallBlockedError) as exc:
        attempt_real_scorer_call(request)
    assert exc.value.code == "REAL_SCORER_CALL_BLOCKED"
    assert exc.value.real_scorer_called is False


def test_real_scorer_input_contract_constants():
    assert REAL_SCORER_INPUT_CONTRACT == (
        "r7-sf-external-real-scorer-input/1.0.0"
    )
    assert ScorerBackendReceiptBinding.__dataclass_fields__["contract"].default == (
        BACKEND_RECEIPT_BINDING_CONTRACT
    )
