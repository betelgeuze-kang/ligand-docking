"""Only generated marker classes and the new proposed method execute here."""

import ast
from copy import deepcopy
import hashlib
from types import SimpleNamespace

import pytest

from tools import ligand_nonconvergence_history_control as mod


MARKER_SOURCE = b'''
class ActiveBallLBFGS:
    def __init__(self):
        self.calls = []
        self._initial_h0 = 1.0
        self.context = "GENERATED_FAKE_CONTEXT"
    def _verified_point(self, point):
        self.calls.append(("point", point))
        if point.context != self.context or type(point.active) is not bool:
            raise ValueError("generated point context mismatch")
        return point
    def _verified_history(self, history, point):
        self.calls.append(("history", history, point))
        if (history.context != self.context or history.anchor != point.sha256
                or history.anchor_active is not point.active):
            raise ValueError("generated history context/anchor mismatch")
        return history.normalized
    def _history(self, point, pairs, h0):
        self.calls.append(("produce", point, pairs, h0))
        if type(h0) is not float or not 0.25 <= h0 <= 8.0:
            raise ValueError("generated producer H0 bounds")
        return {"context": self.context, "anchor": point.sha256,
                "active": point.active, "pairs": pairs, "h0": h0}
    def initial_history(self, point):
        point = self._verified_point(point)
        return self._history(point, (), self._initial_h0)
    def propose(self, *args):
        raise AssertionError("optimizer must not execute")
    def evaluate(self, *args):
        raise AssertionError("E/F must not execute")
'''


def _append(source=MARKER_SOURCE, **overrides):
    roles = {"expected_bytes": len(source), "expected_sha256": hashlib.sha256(source).hexdigest(),
             "evidence_namespace": "SYNTHETIC_MARKER_ONLY"}
    roles.update(overrides)
    return mod._append_pinned(source, **roles)


def _policy():
    proposal = _append()
    namespace = {}
    # This source is the synthetic fixture above, never original source.
    exec(compile(proposal.module_ast, "<generated-history-control-marker>", "exec"), namespace)
    return namespace["ActiveBallLBFGS"](), proposal


def _inputs():
    point = SimpleNamespace(context="GENERATED_FAKE_CONTEXT", sha256="GENERATED_FAKE_ANCHOR", active=False)
    normalized = SimpleNamespace(h0_nm2_mol_per_kj=2.5)
    history = SimpleNamespace(context=point.context, anchor=point.sha256,
                              anchor_active=point.active,
                              pairs=("GENERATED_PAIR_A", "GENERATED_PAIR_B"),
                              h0_nm2_mol_per_kj=9.0, normalized=normalized)
    return point, history


def test_delegates_in_order_and_preserves_verified_h0_with_empty_pairs():
    policy, proposal = _policy()
    point, history = _inputs()
    before_point, before_history = deepcopy(vars(point)), deepcopy(vars(history))
    result = policy.reset_history_preserving_h0(point, history)
    assert [call[0] for call in policy.calls] == ["point", "history", "produce"]
    assert policy.calls[1][1] is history and policy.calls[1][2] is point
    assert policy.calls[2][1] is point and policy.calls[2][2] == ()
    assert result["h0"].hex() == history.normalized.h0_nm2_mol_per_kj.hex()
    assert result["h0"] != policy._initial_h0 and result["h0"] != history.h0_nm2_mol_per_kj
    assert result["pairs"] == () and result["context"] == point.context
    assert result["anchor"] == point.sha256
    assert result["active"] is point.active
    assert vars(point) == before_point and vars(history) == before_history
    assert proposal.evidence_namespace == "SYNTHETIC_MARKER_ONLY"
    assert proposal.source_execution_count == 0 and proposal.actual_api_qualified is False
    assert proposal.physical_launch_allowed is False and proposal.actual_history_created is False


def test_original_initial_history_still_uses_initial_h0():
    policy, _ = _policy()
    point, _ = _inputs()
    assert policy.initial_history(point)["h0"] == 1.0


@pytest.mark.parametrize("field", ["point_context", "history_context", "history_anchor", "history_active"])
def test_existing_validation_refusal_precedes_production(field):
    policy, _ = _policy()
    point, history = _inputs()
    if field == "point_context":
        point.context = "OTHER_GENERATED_CONTEXT"
    elif field == "history_context":
        history.context = "OTHER_GENERATED_CONTEXT"
    elif field == "history_anchor":
        history.anchor = "OTHER_GENERATED_ANCHOR"
    else:
        history.anchor_active = True
    before = deepcopy(vars(history))
    with pytest.raises(ValueError, match="mismatch"):
        policy.reset_history_preserving_h0(point, history)
    assert [call[0] for call in policy.calls] == (["point"] if field == "point_context" else ["point", "history"])
    assert vars(history) == before


def test_verified_point_is_passed_to_both_existing_helpers():
    policy, _ = _policy()
    point, history = _inputs()
    verified_point = SimpleNamespace(context=point.context, sha256=point.sha256, active=point.active)
    policy._verified_point = lambda supplied: verified_point
    result = policy.reset_history_preserving_h0(point, history)
    assert policy.calls[0][2] is verified_point and policy.calls[1][1] is verified_point
    assert result["anchor"] == verified_point.sha256


@pytest.mark.parametrize("h0", [0.0, 9.0, True])
def test_normalized_h0_still_passes_through_existing_producer_bounds(h0):
    policy, _ = _policy()
    point, history = _inputs()
    history.normalized.h0_nm2_mol_per_kj = h0
    with pytest.raises(ValueError, match="producer H0 bounds"):
        policy.reset_history_preserving_h0(point, history)
    assert [call[0] for call in policy.calls] == ["point", "history", "produce"]
    assert policy.calls[-1][3] is h0 and history.pairs == ("GENERATED_PAIR_A", "GENERATED_PAIR_B")


def test_no_caller_h0_argument_and_producer_failure_is_not_retried():
    policy, _ = _policy()
    point, history = _inputs()
    with pytest.raises(TypeError):
        policy.reset_history_preserving_h0(point, history, h0=1.0)
    assert policy.calls == []
    calls = []
    def refuse(*args):
        calls.append(args)
        raise RuntimeError("generated producer failure")
    policy._history = refuse
    with pytest.raises(RuntimeError, match="producer failure"):
        policy.reset_history_preserving_h0(point, history)
    assert len(calls) == 1 and calls[0][1] == ()


def test_entire_original_ast_is_unchanged_after_removing_only_new_method():
    proposal = _append()
    before = ast.dump(ast.parse(MARKER_SOURCE), include_attributes=False)
    cls = next(node for node in proposal.module_ast.body if type(node) is ast.ClassDef)
    added = cls.body.pop()
    assert added.name == mod.METHOD_NAME
    assert ast.dump(proposal.module_ast, include_attributes=False) == before
    assert mod._ast_sha(proposal.module_ast) == proposal.original_ast_sha256
    assert ast.dump(added, include_attributes=False) == ast.dump(ast.parse(mod.METHOD_SOURCE).body[0], include_attributes=False)


def test_static_proposal_never_executes_source_imports_or_poisonous_bodies(tmp_path):
    poison = tmp_path / "source-executed"
    source = (f"from pathlib import Path\nPath({str(poison)!r}).write_text('bad')\n"
              "import nonexistent_original_provider\n").encode() + MARKER_SOURCE
    proposal = _append(source)
    assert proposal.original_ast_preserved and not poison.exists()


def test_public_pin_cannot_be_relearned_from_a_caller_fixture():
    with pytest.raises(mod.HistoryControlRefusal, match="bytes/SHA256 changed"):
        mod.propose_reset_history(MARKER_SOURCE)


def test_private_marker_pin_cannot_claim_original_evidence_namespace():
    with pytest.raises(mod.HistoryControlRefusal, match="fixed original source pin"):
        _append(evidence_namespace="PINNED_UNAPPLIED_ORIGINAL")


@pytest.mark.parametrize("changes", [
    {"expected_bytes": True}, {"expected_sha256": "z" * 64},
    {"expected_sha256": "0" * 64}, {"expected_bytes": len(MARKER_SOURCE) + 1},
    {"evidence_namespace": "ACTUAL_RUNTIME"},
])
def test_pin_and_namespace_roles_refuse(changes):
    with pytest.raises(mod.HistoryControlRefusal):
        _append(**changes)


@pytest.mark.parametrize("source", [
    MARKER_SOURCE + b"\nclass ActiveBallLBFGS: pass\n",
    MARKER_SOURCE.replace(b"class ActiveBallLBFGS:", b"@unknown_decorator\nclass ActiveBallLBFGS:"),
    MARKER_SOURCE.replace(b"class ActiveBallLBFGS:", b"class ActiveBallLBFGS(UnknownBase):"),
    MARKER_SOURCE.replace(b"class ActiveBallLBFGS:", b"class ActiveBallLBFGS(metaclass=UnknownMeta):"),
    MARKER_SOURCE.replace(b"def _verified_history(self, history, point):", b"async def _verified_history(self, history, point):"),
    MARKER_SOURCE.replace(b"def _verified_history(self, history, point):", b"def _verified_history(self, point, history):"),
    MARKER_SOURCE.replace(b"def _history(self, point, pairs, h0):", b"def _history(self, point, pairs, h0=1.0):"),
    MARKER_SOURCE + b"\nActiveBallLBFGS = None\n",
    MARKER_SOURCE + b"\n    reset_history_preserving_h0 = None\n",
    MARKER_SOURCE + b"\n    def reset_history_preserving_h0(self, point, history): pass\n",
    MARKER_SOURCE + b"\n    def _verified_point(self, point): pass\n",
    MARKER_SOURCE.replace(b"    def _history", b"    @unknown_decorator\n    def _history"),
])
def test_unsupported_or_rebound_source_structure_refuses(source):
    with pytest.raises(mod.HistoryControlRefusal):
        _append(source)


def test_independent_support_fingerprint_rejects_changed_helper_body():
    fingerprints = dict(_append().support_ast_sha256)
    changed = MARKER_SOURCE.replace(b"return history.normalized", b"return history")
    with pytest.raises(mod.HistoryControlRefusal, match="fingerprint changed"):
        _append(changed, expected_support_ast=fingerprints)


def test_independent_original_ast_fingerprint_rejects_changed_members():
    original = _append().original_ast_sha256
    changed = MARKER_SOURCE.replace(b"optimizer must not execute", b"changed original optimizer body")
    with pytest.raises(mod.HistoryControlRefusal, match="original/compiler AST fingerprint changed"):
        _append(changed, expected_original_ast=original)


def test_non_bytes_and_malformed_source_refuse_without_execution():
    with pytest.raises(mod.HistoryControlRefusal, match="exact bytes"):
        _append_pins = {"expected_bytes": 1, "expected_sha256": "0" * 64,
                        "evidence_namespace": "SYNTHETIC_MARKER_ONLY"}
        mod._append_pinned(object(), **_append_pins)
    with pytest.raises(mod.HistoryControlRefusal, match="Python AST"):
        _append(b"this is not valid python (\n")
