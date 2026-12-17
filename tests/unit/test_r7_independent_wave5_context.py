"""Independent Wave 5 QA: shared target context and candidate binding.

Synthetic only.  Covers the SF-1 "1gpk shared context" requirement:

* one receptor/context per target, reused and deterministic across builds;
* fail-closed rejection of context mixing (wrong target, wrong context digest,
  modified receptor atoms, changed ligand topology/order, charge mismatch,
  reference ligand mismatch);
* candidate/proposal binding and order sensitivity of the candidate set;
* the frozen SF-1 selection record is target-scoped and its digest is stable;
* entry-level refusals when Agent B's module is present.

No molecule loading, no docking, no real scorer call.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking.external_pose_adapter import (
    INVALID_CANDIDATE,
    ORIGINAL_POSE,
    POCKET_CONTEXT_MISMATCH,
    ExternalPoseAdapterError,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    ExternalScoringBatchError,
    build_external_scoring_batch,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (
    ExternalScoringContextMixError,
    SharedExternalScoringContextRegistry,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_CANDIDATE_SET_MISMATCH,
    APPROVAL_CONTEXT_MISMATCH,
    APPROVAL_TARGET_MISMATCH,
    SF1_SCOPE,
    ScoringRunApproval,
    binding_identity_sha256,
    candidate_set_sha256,
    verify_scoring_run_approval,
)
from betelgeuze_engine_v2.docking.external_target_context_contract import (
    TARGET_CONTEXT_IDENTITY_MISMATCH,
    TARGET_CONTEXT_MIXING,
    TargetContextContractError,
    assert_context_matches_inputs,
    build_shared_target_context,
    register_target_scoring_context,
)

from tests.unit.r7_sf_fixtures import (
    METHANOL_BONDS,
    METHANOL_CHARGES,
    METHANOL_ELEMENTS,
    SHA_A,
    SHA_B,
    SHA_C,
    SHA_D,
    SHA_E,
    SHA_F,
    ligand_topology,
    pose_input,
    reference_binding,
    scoring_context,
)
from tests.unit.r7_sf_wave3_fixtures import (
    NOW,
    batch_for,
    four_candidates,
    make_approval,
    make_binding,
    make_mock_scorer,
    target_context_inputs,
    wave3_context,
)

ROOT = Path(__file__).resolve().parents[2]
SELECTION_PATH = ROOT / "r7-evidence" / "r7-sf-1-selection" / "selection.json"
SELECTION_CONTRACT = "r7-sf1-selection/1.0.0"
CANDIDATE_SET_CONTRACT = "r7-sf1-candidate-set/1.0.0"

try:  # Agent B's separate module: never import the native extension here
    from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
except ImportError:  # pragma: no cover - only before Agent B lands
    entry = None

requires_entry = pytest.mark.skipif(
    entry is None, reason="NOT_YET_PRESENT: external_real_scorer_entry.py is absent"
)


# --- independent helpers (kept local: this file must not add shared fixtures) --

def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(payload: object) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


SOURCE_TEXT = b"# synthetic scorer source fixture\n"
EXTENSION_BYTES = b"synthetic native extension bytes"
CARGO_LOCK_BYTES = b"synthetic cargo lock bytes\n"


def _pin(tmp_path: Path, context):
    from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
        NativeExtensionIdentityPin,
        ScorerBackendReceiptBinding,
        ScorerIdentityPin,
    )
    from betelgeuze_engine_v2.docking.external_scorer_connector import (
        REAL_SCORER_MODULE,
        REAL_SCORER_QUALNAME,
    )

    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / "scorer_v1.py"
    source.write_bytes(SOURCE_TEXT)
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
        implementation_source_sha256=_sha(SOURCE_TEXT),
        options_fingerprint_sha256=SHA_D,
    )
    return ScorerIdentityPin(
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        scorer_module=REAL_SCORER_MODULE,
        scorer_qualname=REAL_SCORER_QUALNAME,
        scorer_source_path=str(source),
        implementation_source_sha256=_sha(SOURCE_TEXT),
        scorer_config_sha256=context.scorer_config_sha256,
        scorer_context_fingerprint_sha256=SHA_F,
        backend_id="real-backend-r7",
        native_extension=native,
        backend_receipt=receipt,
    )


def _prepared(tmp_path: Path, context=None):
    from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
        prepare_target_scoring_inputs,
    )

    context = _gpk_context() if context is None else context
    pin = _pin(tmp_path, context)
    registry = SharedExternalScoringContextRegistry()
    inputs = target_context_inputs(context)
    prepared = prepare_target_scoring_inputs(
        context.target_id,
        loader=lambda target_id: inputs,
        registry=registry,
        scorer_pin=pin,
    )
    return context, pin, prepared, registry, inputs


def _gpk_context(**changes):
    defaults = dict(
        target_id="1gpk",
        receptor_system_sha256=SHA_E,
        receptor_atom_count=100,
        scorer_id="betelgeuze.engine_v2_chemistry_pose_scorer",
        scorer_version="1.0.0",
        scorer_config_sha256=SHA_B,
    )
    defaults.update(changes)
    return wave3_context(**defaults)


def _request(prepared, candidates, *, selection_sha256=SHA_A, ids=None):
    return entry.Sf1ScoringRequest(
        prepared_target=prepared,
        candidates=tuple(candidates),
        selection_sha256=selection_sha256,
        selection_candidate_ids=tuple(
            ids if ids is not None else [c.candidate_id for c in candidates]
        ),
    )


def _approval(prepared, candidates, *, selection_sha256=SHA_A, ids=None, **overrides):
    batch = build_external_scoring_batch(prepared.context, candidates)
    base = make_approval(
        batch, prepared.scorer_binding, scope=SF1_SCOPE, max_calls=4, **overrides
    )
    return entry.Sf1ExecutionApproval.create(
        base,
        selection_sha256=selection_sha256,
        selection_candidate_ids=tuple(
            ids if ids is not None else [c.candidate_id for c in candidates]
        ),
        code_sha256=entry.entry_module_source_sha256(),
        scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
    )


def _mock_factory(calls: list):
    def factory(request):
        def seam(pose, context):
            calls.append((pose.candidate_id, context.fingerprint_sha256))
            return entry.ScoreResult(score=-1.25)

        return seam

    return factory


# --- determinism and one shared context per target ---------------------------

def test_identical_builds_share_one_deterministic_fingerprint():
    context = _gpk_context()
    first_registry = SharedExternalScoringContextRegistry()
    second_registry = SharedExternalScoringContextRegistry()
    first = build_shared_target_context(
        "1gpk",
        loader=lambda target_id: target_context_inputs(context),
        registry=first_registry,
    )
    second = build_shared_target_context(
        "1gpk",
        loader=lambda target_id: target_context_inputs(context),
        registry=second_registry,
    )
    assert first.context.fingerprint_sha256 == second.context.fingerprint_sha256
    assert first.reused is False and second.reused is False
    first.context.assert_same_context(second.context)
    second.context.assert_same_context(first.context)


def test_second_build_reuses_without_calling_loader():
    context = _gpk_context()
    registry = SharedExternalScoringContextRegistry()
    first = build_shared_target_context(
        "1gpk",
        loader=lambda target_id: target_context_inputs(context),
        registry=registry,
    )

    def forbidden(target_id):
        raise AssertionError("loader must not be called for an existing context")

    second = build_shared_target_context("1gpk", loader=forbidden, registry=registry)
    assert second.reused is True
    assert second.loader_called is False
    assert second.context is first.context
    assert registry.created_count == 1
    assert registry.reused_count == 1


def test_identical_inputs_registered_twice_are_reused_not_mixed():
    context = _gpk_context()
    registry = SharedExternalScoringContextRegistry()
    first = register_target_scoring_context(
        target_context_inputs(context), registry=registry
    )
    second = register_target_scoring_context(
        target_context_inputs(context), registry=registry
    )
    assert first.reused is False
    assert second.reused is True
    assert first.context is second.context
    assert registry.created_count == 1


def test_two_targets_get_two_distinct_shared_contexts():
    registry = SharedExternalScoringContextRegistry()
    gpk = _gpk_context()
    other = wave3_context(
        target_id="3b27", receptor_system_sha256=SHA_A, receptor_atom_count=222
    )
    build_shared_target_context(
        "1gpk", loader=lambda t: target_context_inputs(gpk), registry=registry
    )
    build_shared_target_context(
        "3b27", loader=lambda t: target_context_inputs(other), registry=registry
    )
    assert registry.target_ids == ("1gpk", "3b27")
    assert registry.get("1gpk").fingerprint_sha256 != registry.get("3b27").fingerprint_sha256
    assert registry.created_count == 2


# --- mixing rejection --------------------------------------------------------

def test_different_receptor_system_for_same_target_is_mixing():
    registry = SharedExternalScoringContextRegistry()
    base = _gpk_context()
    changed = _gpk_context(receptor_system_sha256=SHA_C)
    register_target_scoring_context(target_context_inputs(base), registry=registry)
    with pytest.raises(TargetContextContractError) as exc:
        register_target_scoring_context(target_context_inputs(changed), registry=registry)
    assert exc.value.code == TARGET_CONTEXT_MIXING


def test_receptor_atom_count_change_is_mixing():
    registry = SharedExternalScoringContextRegistry()
    base = _gpk_context()
    changed = _gpk_context(receptor_atom_count=101)
    register_target_scoring_context(target_context_inputs(base), registry=registry)
    with pytest.raises(TargetContextContractError) as exc:
        register_target_scoring_context(target_context_inputs(changed), registry=registry)
    assert exc.value.code == TARGET_CONTEXT_MIXING


def test_wrong_target_identity_in_receptor_bundle_is_rejected():
    from betelgeuze_engine_v2.docking.external_target_context_contract import (
        TargetContextInputs,
    )

    context = _gpk_context()
    good = target_context_inputs(context)
    with pytest.raises(TargetContextContractError) as exc:
        TargetContextInputs(
            target_id="1gpk",
            receptor=replace(good.receptor, target_id="3b27"),
            ligand_reference=good.ligand_reference,
            scorer=good.scorer,
        )
    assert exc.value.code == TARGET_CONTEXT_IDENTITY_MISMATCH


def test_assert_context_matches_inputs_detects_changed_receptor():
    context = _gpk_context()
    inputs = target_context_inputs(context)
    changed = replace(inputs, receptor=replace(inputs.receptor, receptor_atom_count=99))
    with pytest.raises(TargetContextContractError) as exc:
        assert_context_matches_inputs(context, changed)
    assert exc.value.code == TARGET_CONTEXT_IDENTITY_MISMATCH


def test_ligand_topology_atom_reorder_is_a_different_context():
    # same ligand system digest, reordered local bond graph: the elements order
    # changes, so the context fingerprint must change and mixing is rejected.
    reordered_elements = ("O", "C", "H", "H", "H", "H")
    reordered_bonds = ((0, 1), (0, 2), (0, 3), (0, 4), (1, 5))
    reordered_charges = (0,) * 6
    original = _gpk_context()
    reordered = _gpk_context(
        topology=ligand_topology(
            elements=reordered_elements,
            bonds=reordered_bonds,
            formal_charges=reordered_charges,
            system_sha256=original.ligand_topology.system_sha256,
        )
    )
    assert original.ligand_topology.structure_sha256 != (
        reordered.ligand_topology.structure_sha256
    )
    assert original.fingerprint_sha256 != reordered.fingerprint_sha256

    registry = SharedExternalScoringContextRegistry()
    register_target_scoring_context(target_context_inputs(original), registry=registry)
    with pytest.raises(TargetContextContractError) as exc:
        register_target_scoring_context(target_context_inputs(reordered), registry=registry)
    assert exc.value.code == TARGET_CONTEXT_MIXING


def test_changed_charge_model_is_a_different_context():
    base = _gpk_context()
    changed = _gpk_context(charge_model="mmff94")
    assert base.fingerprint_sha256 != changed.fingerprint_sha256
    registry = SharedExternalScoringContextRegistry()
    register_target_scoring_context(target_context_inputs(base), registry=registry)
    with pytest.raises(TargetContextContractError) as exc:
        register_target_scoring_context(target_context_inputs(changed), registry=registry)
    assert exc.value.code == TARGET_CONTEXT_MIXING


def test_changed_partial_charges_digest_is_a_different_context():
    base = _gpk_context()
    changed = _gpk_context(ligand_partial_charges_sha256=SHA_A)
    assert base.fingerprint_sha256 != changed.fingerprint_sha256
    registry = SharedExternalScoringContextRegistry()
    register_target_scoring_context(target_context_inputs(base), registry=registry)
    with pytest.raises(TargetContextContractError) as exc:
        register_target_scoring_context(target_context_inputs(changed), registry=registry)
    assert exc.value.code == TARGET_CONTEXT_MIXING


def test_changed_reference_ligand_is_a_different_context():
    base = _gpk_context()
    changed = _gpk_context(
        reference=reference_binding(
            reference_ligand_sha256=SHA_A,
            reference_residue_sha256=SHA_F,
            mapping_sha256=SHA_B,
        )
    )
    assert base.fingerprint_sha256 != changed.fingerprint_sha256
    registry = SharedExternalScoringContextRegistry()
    register_target_scoring_context(target_context_inputs(base), registry=registry)
    with pytest.raises(TargetContextContractError) as exc:
        register_target_scoring_context(target_context_inputs(changed), registry=registry)
    assert exc.value.code == TARGET_CONTEXT_MIXING


def test_foreign_candidate_context_is_rejected_before_any_batch():
    original = _gpk_context()
    mixed = _gpk_context(receptor_system_sha256=SHA_C)
    batch_context = original
    foreign_candidate = pose_input(mixed, candidate_id="foreign")
    with pytest.raises(ExternalScoringBatchError) as exc:
        build_external_scoring_batch(batch_context, (foreign_candidate,))
    assert exc.value.code == POCKET_CONTEXT_MISMATCH


def test_batch_for_another_target_rejects_candidates():
    one = _gpk_context()
    other = wave3_context(
        target_id="3b27", receptor_system_sha256=SHA_A, receptor_atom_count=222
    )
    candidates = four_candidates(one)
    with pytest.raises((ExternalPoseAdapterError, ValueError)) as exc:
        build_external_scoring_batch(other, candidates)
    code = getattr(exc.value, "code", None)
    assert code == POCKET_CONTEXT_MISMATCH or "target" in str(exc.value)


# --- candidate/proposal binding ----------------------------------------------

def test_candidate_set_digest_is_order_sensitive():
    context = _gpk_context()
    candidates = four_candidates(context)
    forward = build_external_scoring_batch(context, candidates)
    reversed_batch = build_external_scoring_batch(context, tuple(reversed(candidates)))
    assert candidate_set_sha256(forward) == candidate_set_sha256(
        build_external_scoring_batch(context, candidates)
    )
    assert candidate_set_sha256(forward) != candidate_set_sha256(reversed_batch)


def test_candidate_set_digest_binds_proposal_index_and_identity():
    context = _gpk_context()
    candidates = four_candidates(context)
    batch = build_external_scoring_batch(context, candidates)
    assert [c.proposal_index for c in batch.candidates] == [0, 1, 2, 3]
    identities = [c.candidate_identity_sha256 for c in batch.candidates]
    assert len(set(identities)) == 4
    # the batch re-binds proposal_index to the positional order, so a caller
    # cannot smuggle a stale index past the batch: explicit indices are replaced.
    indexed = tuple(replace(c, proposal_index=7) for c in candidates)
    rebound = build_external_scoring_batch(context, indexed)
    assert [c.proposal_index for c in rebound.candidates] == [0, 1, 2, 3]
    assert candidate_set_sha256(batch) == candidate_set_sha256(rebound)


def test_reordered_batch_is_rejected_against_original_approval():
    context = _gpk_context()
    candidates = four_candidates(context)
    forward = build_external_scoring_batch(context, candidates)
    binding = make_binding(context)
    approval = make_approval(forward, binding, scope="SF-0")
    reversed_batch = build_external_scoring_batch(context, tuple(reversed(candidates)))
    with pytest.raises(Exception) as exc:
        verify_scoring_run_approval(
            approval,
            batch=reversed_batch,
            context=context,
            binding=binding,
            expected_scope="SF-0",
        )
    assert getattr(exc.value, "code", None) == APPROVAL_CANDIDATE_SET_MISMATCH


def test_candidate_identity_changes_with_binding_fields():
    context = _gpk_context()
    first = pose_input(context, candidate_id="c1")
    renamed = pose_input(context, candidate_id="c2")
    moved = pose_input(context, candidate_id="c1", coordinates=((0.0, 0.0, 1.0),) + (
        (1.43, 0, 0), (-0.36, 1.03, 0), (-0.36, -0.51, 0.89), (-0.36, -0.51, -0.89), (2.39, 0, 0)
    ))
    assert first.candidate_identity_sha256 != renamed.candidate_identity_sha256
    assert first.candidate_identity_sha256 != moved.candidate_identity_sha256


# --- frozen SF-1 selection record -------------------------------------------

def _selection() -> dict:
    if not SELECTION_PATH.is_file():
        pytest.skip("SF-1 selection artifact is not present")
    return json.loads(SELECTION_PATH.read_text(encoding="utf-8"))


def test_selection_digest_recomputes_and_is_target_scoped():
    selection = _selection()
    assert selection["contract"] == SELECTION_CONTRACT
    assert selection["candidate_set_contract"] == CANDIDATE_SET_CONTRACT
    digest = hashlib.sha256(
        _canonical(
            {
                "contract": CANDIDATE_SET_CONTRACT,
                "target_id": selection["selected_target"],
                "candidate_ids": selection["candidate_ids"],
            }
        )
    ).hexdigest()
    assert digest == selection["candidate_set_sha256"]
    assert selection["selected_target"] == "1gpk"
    assert selection["candidate_ids"] == [
        "1gpk_159",
        "1gpk_182",
        "1gpk_194",
        "1gpk_231",
    ]
    # selection is never backfilled from another target
    assert all(cid.startswith("1gpk_") for cid in selection["candidate_ids"])
    eligible_targets = selection["eligible_targets"]
    assert eligible_targets == ["1gpk", "3b27"]


def test_selection_digest_changes_if_candidates_are_reordered_or_dropped():
    selection = _selection()
    contract = selection["candidate_set_contract"]
    target = selection["selected_target"]
    ids = selection["candidate_ids"]

    def digest(ordered):
        return hashlib.sha256(
            _canonical(
                {"contract": contract, "target_id": target, "candidate_ids": list(ordered)}
            )
        ).hexdigest()

    base = digest(ids)
    assert base == selection["candidate_set_sha256"]
    assert digest(list(reversed(ids))) != base
    assert digest(ids[:3]) != base
    assert digest(ids + ["1gpk_239"]) != base
    assert digest(ids[:3] + ["1gpk_239"]) != base


def test_selection_digest_cannot_authorize_a_different_batch():
    selection = _selection()
    context = _gpk_context()
    batch = batch_for(context)
    binding = make_binding(context)
    forged = ScoringRunApproval.create(
        approval_id="selection-forgery",
        scope=SF1_SCOPE,
        target_id=batch.target_id,
        candidate_set_sha256=selection["candidate_set_sha256"],
        context_fingerprint_sha256=context.fingerprint_sha256,
        binding_sha256=binding_identity_sha256(binding),
        backend_id=binding.backend_id,
        implementation_source_sha256=binding.implementation_source_sha256,
        scorer_config_fingerprint_sha256=binding.scorer_config_fingerprint_sha256,
        max_calls=4,
        issued_at_utc="2026-01-01T00:00:00Z",
        expires_at_utc="2026-01-02T00:00:00Z",
    )
    with pytest.raises(Exception) as exc:
        verify_scoring_run_approval(
            forged,
            batch=batch,
            context=context,
            binding=binding,
            expected_scope=SF1_SCOPE,
        )
    assert getattr(exc.value, "code", None) == APPROVAL_CANDIDATE_SET_MISMATCH


# --- entry-level context controls (Agent B) ---------------------------------

@requires_entry
def test_entry_refuses_candidate_from_another_context(tmp_path):
    context, pin, prepared, registry, inputs = _prepared(tmp_path / "pin")
    other = _gpk_context(receptor_system_sha256=SHA_C)
    candidates = four_candidates(context)
    foreign = pose_input(other, candidate_id="foreign")
    # approval bound to the valid single-candidate batch; the request adds a
    # candidate from a different shared context.
    approval = _approval(prepared, [candidates[0]])
    calls: list = []
    with pytest.raises((entry.Sf1ContextError, entry.Sf1EntryError)) as exc:
        entry.run_approved_sf1_scoring(
            _request(prepared, [candidates[0], foreign]),
            approval,
            scorer_factory=_mock_factory(calls),
            clock=lambda: NOW,
            ledger_root=tmp_path / "ledger",
        )
    assert exc.value.code in (
        "CONTEXT_MISMATCH",
        "TARGET_MISMATCH",
        "INPUT_INVALID",
        "CANDIDATE_SET_MISMATCH",
        "APPROVAL_CANDIDATE_SET_MISMATCH",
        "POCKET_CONTEXT_MISMATCH",
    )
    assert calls == []


@requires_entry
def test_entry_refuses_approval_for_another_context(tmp_path):
    context, pin, prepared, registry, inputs = _prepared(tmp_path / "pin")
    other = _gpk_context(receptor_system_sha256=SHA_C)
    candidates = four_candidates(context)
    batch = build_external_scoring_batch(context, candidates)
    # candidate set matches the request batch, but the context fingerprint and
    # binding belong to a different shared target context.
    foreign_binding = make_binding(other)
    forged_base = ScoringRunApproval.create(
        approval_id="foreign-context",
        scope=SF1_SCOPE,
        target_id=context.target_id,
        candidate_set_sha256=candidate_set_sha256(batch),
        context_fingerprint_sha256=other.fingerprint_sha256,
        binding_sha256=binding_identity_sha256(foreign_binding),
        backend_id=foreign_binding.backend_id,
        implementation_source_sha256=foreign_binding.implementation_source_sha256,
        scorer_config_fingerprint_sha256=foreign_binding.scorer_config_fingerprint_sha256,
        max_calls=4,
        issued_at_utc="2026-01-01T00:00:00Z",
        expires_at_utc="2026-01-02T00:00:00Z",
    )
    forged = entry.Sf1ExecutionApproval.create(
        forged_base,
        selection_sha256=SHA_A,
        selection_candidate_ids=tuple(c.candidate_id for c in candidates),
        code_sha256=entry.entry_module_source_sha256(),
        scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
    )
    calls: list = []
    with pytest.raises(entry.Sf1EntryError) as exc:
        entry.run_approved_sf1_scoring(
            _request(prepared, candidates),
            forged,
            scorer_factory=_mock_factory(calls),
            clock=lambda: NOW,
            ledger_root=tmp_path / "ledger",
        )
    assert exc.value.code in (
        "APPROVAL_CONTEXT_MISMATCH",
        "APPROVAL_BINDING_MISMATCH",
    )
    assert calls == []


@requires_entry
def test_entry_accepts_deterministic_context_rebuild(tmp_path):
    context, pin, prepared, registry, inputs = _prepared(tmp_path / "pin")
    candidates = four_candidates(context)
    approval = _approval(prepared, candidates)
    rebuilt_context = _gpk_context()
    # same pin files (same paths, same bytes) so the scorer identity pin is
    # reproducible; only the context build is repeated from scratch.
    second_pin = _pin(tmp_path / "pin", rebuilt_context)
    from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
        prepare_target_scoring_inputs,
    )

    rebuilt = prepare_target_scoring_inputs(
        "1gpk",
        loader=lambda target_id: target_context_inputs(rebuilt_context),
        registry=SharedExternalScoringContextRegistry(),
        scorer_pin=second_pin,
    )
    assert rebuilt.context.fingerprint_sha256 == prepared.context.fingerprint_sha256
    assert rebuilt.scorer_binding_sha256 == prepared.scorer_binding_sha256
    calls: list = []
    result = entry.run_approved_sf1_scoring(
        _request(rebuilt, candidates),
        approval,
        scorer_factory=_mock_factory(calls),
        clock=lambda: NOW,
        ledger_root=tmp_path / "ledger",
    )
    assert len(calls) == 4
    assert result.summary["real_scorer_called"] == 0
