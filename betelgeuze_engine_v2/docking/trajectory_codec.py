"""Strict, dependency-free codec for the research trajectory JSON envelope.

The envelope is produced by the Rust recorder.  This module is deliberately
independent of that writer: it validates the exact schema, rejects duplicate
keys/non-finite numbers/dangling references, and re-computes the trailing
`trajectory_sha256` from the canonical body.
"""

from __future__ import annotations

import hashlib
import copy
import json
import math
import re
from typing import Any

TRAJECTORY_SCHEMA_ID = "betelgeuze.refinement_trajectory/1.0.0"
MAX_TRAJECTORY_BYTES = 64 * 1024 * 1024
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_IDENTITY_KEYS = (
    "search_input_sha256",
    "search_config_sha256",
    "evaluator_config_sha256",
    "candidate_universe_sha256",
    "source_manifest_sha256",
    "production_receipt_sha256",
)
_UNITS = {
    "coordinates": "angstrom",
    "energy_kcal_per_mol": "kcal/mol",
    "force_mean": "kcal/mol/angstrom",
    "torque_mean": "kcal/mol/per_radian",
    "translation": "angstrom",
    "rotation_vector": "radians",
}
_TOP_KEYS = {
    "schema_id", "identity", "units", "counts", "atom_mapping", "status",
    "truncated_reason", "candidate_runs", "states", "evaluations", "events",
    "steps", "trials", "trajectory_sha256",
}
_STATUS = {"Complete", "Truncated", "RecorderFailed"}
_CANDIDATE_STATUS = {"Succeeded", "EvaluationFailed", "InvalidProposal", "TraceTruncated"}
_FAILURE_KIND = {"EvaluationFailed", "InvalidProposal", "TraceTruncated"}
_EVENT_KIND = {
    "RunStart", "InitialState", "Evaluation", "Proposal", "Decision",
    "StateCommit", "TraceError", "RunEnd",
}
_DECISION = {
    "CommitUnconditional", "AcceptByObjective", "RejectByObjective",
    "EvaluationFailed", "InvalidProposal",
}
_PHASE = {"PreStep", "Final"}
_OUTCOME = {"Success", "EvaluatorFailure", "NonFiniteEnergy", "NonFiniteForce"}


class TrajectoryCodecError(ValueError):
    """The envelope is not a valid research trajectory record."""


def _fail(message: str) -> None:
    raise TrajectoryCodecError(message)


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            _fail(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result):
        _fail(f"{name} must be finite")
    return result


def _uint(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        _fail(f"{name} must be a non-negative integer")
    return value


def _sha(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        _fail(f"{name} must be a lowercase 64-hex digest")
    return value


def _vec(value: Any, name: str) -> list[float]:
    if not isinstance(value, list) or len(value) != 3:
        _fail(f"{name} must be a 3-vector")
    return [_finite(v, name) for v in value]


def _optional_vec(value: Any, name: str) -> list[float] | None:
    return None if value is None else _vec(value, name)


def _keys(obj: Any, expected: set[str], name: str) -> dict[str, Any]:
    if not isinstance(obj, dict):
        _fail(f"{name} must be an object")
    missing = expected - set(obj)
    extra = set(obj) - expected
    if missing or extra:
        _fail(f"{name} keys mismatch: missing={sorted(missing)} extra={sorted(extra)}")
    return obj


def _canonical(body: dict[str, Any]) -> bytes:
    try:
        return json.dumps(
            body, allow_nan=False, ensure_ascii=True, separators=(",", ":"), sort_keys=False
        ).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise TrajectoryCodecError(f"envelope is not canonical JSON: {exc}") from exc


def decode_trajectory_envelope(text: str, *, require_trials: bool = False) -> dict[str, Any]:
    """Parse and strictly validate one envelope; return the decoded mapping."""
    if not isinstance(text, str):
        _fail("trajectory envelope must be text")
    if len(text.encode("utf-8")) > MAX_TRAJECTORY_BYTES:
        _fail("trajectory envelope exceeds the 16 MiB cap")
    try:
        root = json.loads(text, object_pairs_hook=_pairs, parse_constant=lambda c: _fail(f"non-finite JSON constant: {c}"))
    except TrajectoryCodecError:
        raise
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise TrajectoryCodecError(f"invalid trajectory JSON: {exc}") from exc
    original_root = copy.deepcopy(root)
    trials_present = "trials" in root
    if not trials_present:
        root["trials"] = []
    if "counts" in root and "trials" not in root["counts"]:
        root["counts"]["trials"] = 0
    accounting_raw = root.get("evaluator_accounting") if isinstance(root, dict) else None
    if isinstance(root, dict):
        root = {key: value for key, value in root.items() if key != "evaluator_accounting"}
    root = _keys(root, _TOP_KEYS, "envelope")
    root["evaluator_accounting"] = accounting_raw
    if root["schema_id"] != TRAJECTORY_SCHEMA_ID:
        _fail("unexpected trajectory schema_id")
    identity = _keys(root["identity"], set(_IDENTITY_KEYS), "identity")
    for key in _IDENTITY_KEYS:
        _sha(identity[key], f"identity.{key}")
    if root["units"] != _UNITS:
        _fail("trajectory units do not match the frozen contract")
    if root["status"] not in _STATUS:
        _fail("invalid trajectory status")
    reason = root["truncated_reason"]
    if reason is not None and not isinstance(reason, str):
        _fail("truncated_reason must be string or null")
    mapping = _keys(root["atom_mapping"], {"atom_count", "heavy_atom_indices"}, "atom_mapping")
    atom_count = _uint(mapping["atom_count"], "atom_count")
    heavy = mapping["heavy_atom_indices"]
    if not isinstance(heavy, list):
        _fail("heavy_atom_indices must be a list")
    heavy_ints = [_uint(v, "heavy_atom_indices") for v in heavy]
    if any(i >= atom_count for i in heavy_ints):
        _fail("heavy_atom_indices out of range")

    states = []
    seen_states: set[int] = set()
    for index, item in enumerate(root["states"]):
        item = _keys(item, {"state_id", "slot_index", "coordinates"}, f"states[{index}]")
        state_id = _uint(item["state_id"], "state_id")
        if state_id in seen_states:
            _fail("duplicate state_id")
        seen_states.add(state_id)
        coords = item["coordinates"]
        if not isinstance(coords, list) or not coords:
            _fail("state coordinates must be a non-empty list")
        states.append({
            "state_id": state_id,
            "slot_index": _uint(item["slot_index"], "slot_index"),
            "coordinates": [_vec(c, "coordinate") for c in coords],
        })

    evaluations = []
    seen_evals: set[int] = set()
    for index, item in enumerate(root["evaluations"]):
        item = _keys(item, {"evaluation_id", "evaluated_state_id", "slot_index", "step_index", "phase", "energy_kcal_per_mol", "outcome"}, f"evaluations[{index}]")
        eid = _uint(item["evaluation_id"], "evaluation_id")
        if eid in seen_evals:
            _fail("duplicate evaluation_id")
        seen_evals.add(eid)
        evaluated = item["evaluated_state_id"]
        if evaluated is not None:
            evaluated = _uint(evaluated, "evaluated_state_id")
            if evaluated not in seen_states:
                _fail("evaluated_state_id references an unknown state")
        if item["phase"] not in _PHASE or item["outcome"] not in _OUTCOME:
            _fail("invalid evaluation phase/outcome")
        energy = item["energy_kcal_per_mol"]
        if item["outcome"] == "Success" and energy is None:
            _fail("successful evaluation requires energy")
        if energy is not None:
            energy = _finite(energy, "energy_kcal_per_mol")
        evaluations.append({
            "evaluation_id": eid, "evaluated_state_id": evaluated,
            "slot_index": _uint(item["slot_index"], "slot_index"),
            "step_index": _uint(item["step_index"], "step_index"),
            "phase": item["phase"], "energy_kcal_per_mol": energy, "outcome": item["outcome"],
        })

    events = []
    for index, item in enumerate(root["events"]):
        item = _keys(item, {"sequence", "kind", "slot_index", "step_index", "state_id"}, f"events[{index}]")
        seq = _uint(item["sequence"], "sequence")
        if seq != index:
            _fail("event sequence must be contiguous from zero")
        if item["kind"] not in _EVENT_KIND:
            _fail("invalid event kind")
        sid = item["state_id"]
        if sid is not None:
            sid = _uint(sid, "state_id")
            if sid not in seen_states and item["kind"] != "TraceError":
                _fail("event state_id references an unknown state")
        events.append({"sequence": seq, "kind": item["kind"], "slot_index": _uint(item["slot_index"], "slot_index"), "step_index": _uint(item["step_index"], "step_index"), "state_id": sid})

    steps = []
    for index, item in enumerate(root["steps"]):
        item = _keys(item, {"slot_index", "step_index", "evaluation_id", "decision", "pre_state_id", "proposed_state_id", "committed_state_id", "force_mean", "torque_mean", "translation", "rotation_vector", "error"}, f"steps[{index}]")
        if item["decision"] not in _DECISION:
            _fail("invalid step decision")
        def ref(name: str) -> int | None:
            value = item[name]
            if value is None: return None
            value = _uint(value, name)
            if value not in seen_states and name != "evaluation_id":
                _fail(f"{name} references an unknown state")
            return value
        eid = item["evaluation_id"]
        if eid is not None:
            eid = _uint(eid, "evaluation_id")
            if eid not in seen_evals:
                _fail("step evaluation_id references an unknown evaluation")
        if item["error"] is not None and not isinstance(item["error"], str):
            _fail("step error must be string or null")
        steps.append({"slot_index": _uint(item["slot_index"], "slot_index"), "step_index": _uint(item["step_index"], "step_index"), "evaluation_id": eid, "decision": item["decision"], "pre_state_id": ref("pre_state_id"), "proposed_state_id": ref("proposed_state_id"), "committed_state_id": ref("committed_state_id"), "force_mean": _optional_vec(item["force_mean"], "force_mean"), "torque_mean": _optional_vec(item["torque_mean"], "torque_mean"), "translation": _optional_vec(item["translation"], "translation"), "rotation_vector": _optional_vec(item["rotation_vector"], "rotation_vector"), "error": item["error"]})

    runs = []
    for index, item in enumerate(root["candidate_runs"]):
        item = _keys(item, {"slot_index", "status", "observed_step_count", "last_committed_state_id", "final_evaluation_id", "failure"}, f"candidate_runs[{index}]")
        if item["status"] not in _CANDIDATE_STATUS:
            _fail("invalid candidate status")
        failure = item["failure"]
        if failure is not None:
            failure = _keys(failure, {"kind", "detail"}, "failure")
            if failure["kind"] not in _FAILURE_KIND or not isinstance(failure["detail"], str):
                _fail("invalid failure record")
        for name in ("last_committed_state_id", "final_evaluation_id"):
            value = item[name]
            if value is not None:
                value = _uint(value, name)
                if name == "last_committed_state_id" and value not in seen_states:
                    _fail("candidate state reference is unknown")
                if name == "final_evaluation_id" and value not in seen_evals:
                    _fail("candidate evaluation reference is unknown")
                item[name] = value
        runs.append({"slot_index": _uint(item["slot_index"], "slot_index"), "status": item["status"], "observed_step_count": _uint(item["observed_step_count"], "observed_step_count"), "last_committed_state_id": item["last_committed_state_id"], "final_evaluation_id": item["final_evaluation_id"], "failure": failure})

    trials = []
    for index, item in enumerate(root["trials"]):
        item = _keys(item, {"candidate_run_id", "slot_index", "step_index", "trial_index", "alpha", "energy_before", "trial_energy", "accepted", "rejection_reason", "evaluator_call_index"}, f"trials[{index}]")
        if not isinstance(item["accepted"], bool):
            _fail("trial accepted must be bool")
        if item["rejection_reason"] is not None and not isinstance(item["rejection_reason"], str):
            _fail("trial rejection_reason must be string or null")
        trials.append({
            "candidate_run_id": _uint(item["candidate_run_id"], "candidate_run_id"),
            "slot_index": _uint(item["slot_index"], "slot_index"),
            "step_index": _uint(item["step_index"], "step_index"),
            "trial_index": _uint(item["trial_index"], "trial_index"),
            "evaluator_call_index": _uint(item["evaluator_call_index"], "evaluator_call_index"),
            "alpha": _finite(item["alpha"], "alpha"),
            "energy_before": _finite(item["energy_before"], "energy_before"),
            "trial_energy": None if item["trial_energy"] is None else _finite(item["trial_energy"], "trial_energy"),
            "accepted": item["accepted"],
            "rejection_reason": item["rejection_reason"],
        })

    if require_trials and not trials_present:
        _fail("new payload is missing required trials array")

    counts = _keys(root["counts"], {"states", "evaluations", "events", "steps", "candidate_runs", "trials", "actual_evaluator_calls"}, "counts")
    expected = {"states": len(states), "evaluations": len(evaluations), "events": len(events), "steps": len(steps), "candidate_runs": len(runs), "trials": len(trials)}
    for key, value in expected.items():
        if _uint(counts[key], f"counts.{key}") != value:
            _fail(f"counts.{key} does not match array length")
    _uint(counts["actual_evaluator_calls"], "counts.actual_evaluator_calls")
    accounting = root.get("evaluator_accounting")
    if accounting is not None:
        accounting = _keys(accounting, {
            "actual_evaluator_calls", "observed_evaluation_count", "initial_evaluator_calls",
            "trial_evaluator_calls", "accepted_trial_evaluations", "rejected_trial_evaluations",
            "evaluator_failures", "accounting_complete",
        }, "evaluator_accounting")
        for key in ("actual_evaluator_calls", "observed_evaluation_count", "initial_evaluator_calls",
                    "trial_evaluator_calls", "accepted_trial_evaluations",
                    "rejected_trial_evaluations", "evaluator_failures"):
            _uint(accounting[key], f"evaluator_accounting.{key}")
        if accounting["observed_evaluation_count"] != len(evaluations):
            _fail("evaluator_accounting.observed_evaluation_count does not match evaluations")
        if accounting["initial_evaluator_calls"] != len(runs):
            _fail("evaluator_accounting.initial_evaluator_calls does not match candidate_runs")
        accepted_trials = sum(1 for trial in trials if trial["accepted"])
        rejected_trials = len(trials) - accepted_trials
        if accounting["accepted_trial_evaluations"] != accepted_trials:
            _fail("evaluator_accounting.accepted_trial_evaluations does not match trials")
        if accounting["rejected_trial_evaluations"] != rejected_trials:
            _fail("evaluator_accounting.rejected_trial_evaluations does not match trials")
        if accounting["trial_evaluator_calls"] != len(trials):
            _fail("evaluator_accounting.trial_evaluator_calls does not match trials")
        if bool(accounting["accounting_complete"]):
            if accounting["actual_evaluator_calls"] != len(runs) + len(trials):
                _fail("evaluator_accounting actual calls are not reconciled")
        if accounting["actual_evaluator_calls"] != counts["actual_evaluator_calls"]:
            _fail("evaluator_accounting actual calls do not match counts")
    digest = _sha(root["trajectory_sha256"], "trajectory_sha256")
    body = dict(original_root)
    body.pop("trajectory_sha256")
    if hashlib.sha256(_canonical(body)).hexdigest() != digest:
        _fail("trajectory_sha256 does not bind the canonical body")
    identity = {key: identity[key] for key in _IDENTITY_KEYS}
    return {
        "schema_id": TRAJECTORY_SCHEMA_ID, "identity": identity, "units": dict(_UNITS),
        "counts": {key: counts[key] for key in ("states", "evaluations", "events", "steps", "candidate_runs", "trials", "actual_evaluator_calls")},
        "atom_mapping": {"atom_count": atom_count, "heavy_atom_indices": heavy_ints},
        "status": root["status"], "truncated_reason": reason, "candidate_runs": runs,
        "states": states, "evaluations": evaluations, "events": events, "steps": steps,
        "trials": trials, "trajectory_sha256": digest,
        **({"evaluator_accounting": accounting} if accounting is not None else {}),
    }


def encode_trajectory_envelope(decoded: dict[str, Any]) -> str:
    """Canonical re-encoding; the digest is recomputed, never trusted."""
    body = {k: v for k, v in decoded.items() if k != "trajectory_sha256"}
    body["trajectory_sha256"] = hashlib.sha256(_canonical(body)).hexdigest()
    return _canonical(body).decode("ascii")


def envelope_from_native_trajectory(
    trajectory: dict[str, Any],
    identity: dict[str, str],
    *,
    atom_count: int,
    heavy_atom_indices: Sequence[int],
) -> dict[str, Any]:
    """Bind a raw native trajectory dict into the versioned envelope contract."""
    body = {
        "schema_id": TRAJECTORY_SCHEMA_ID,
        "identity": dict(identity),
        "units": dict(_UNITS),
        "counts": {
            "states": len(trajectory["states"]),
            "evaluations": len(trajectory["evaluations"]),
            "events": len(trajectory["events"]),
            "steps": len(trajectory["steps"]),
            "candidate_runs": len(trajectory["candidate_runs"]),
            "trials": len(trajectory.get("trials", [])),
            "actual_evaluator_calls": trajectory["actual_evaluator_calls"],
        },
        "atom_mapping": {
            "atom_count": atom_count,
            "heavy_atom_indices": list(heavy_atom_indices),
        },
        "evaluator_accounting": {
            "actual_evaluator_calls": trajectory["actual_evaluator_calls"],
            "observed_evaluation_count": len(trajectory["evaluations"]),
            "initial_evaluator_calls": len(trajectory["candidate_runs"]),
            "trial_evaluator_calls": sum(1 for trial in trajectory.get("trials", []) if trial.get("trial_energy") is not None or trial.get("accepted")),
            "accepted_trial_evaluations": sum(1 for trial in trajectory.get("trials", []) if trial.get("accepted")),
            "rejected_trial_evaluations": sum(1 for trial in trajectory.get("trials", []) if not trial.get("accepted") and trial.get("trial_energy") is not None),
            "evaluator_failures": sum(1 for evaluation in trajectory["evaluations"] if evaluation.get("outcome") != "Success"),
            "accounting_complete": trajectory["actual_evaluator_calls"] == len(trajectory["candidate_runs"]) + sum(1 for trial in trajectory.get("trials", []) if trial.get("trial_energy") is not None or trial.get("accepted")),
        },
        "status": trajectory["status"],
        "truncated_reason": trajectory["truncated_reason"],
        "candidate_runs": trajectory["candidate_runs"],
        "states": trajectory["states"],
        "evaluations": trajectory["evaluations"],
        "events": trajectory["events"],
        "steps": trajectory["steps"],
        "trials": trajectory.get("trials", []),
    }
    text = encode_trajectory_envelope(body)
    return decode_trajectory_envelope(text, require_trials=True)
