import hashlib
import json

import pytest

from betelgeuze_engine_v2.docking.trajectory_codec import (
    MAX_TRAJECTORY_BYTES,
    TRAJECTORY_SCHEMA_ID,
    TrajectoryCodecError,
    decode_trajectory_envelope,
    encode_trajectory_envelope,
)

Z = "0" * 64


def _body():
    return {
        "schema_id": TRAJECTORY_SCHEMA_ID,
        "identity": {k: Z for k in (
            "search_input_sha256", "search_config_sha256", "evaluator_config_sha256",
            "candidate_universe_sha256", "source_manifest_sha256", "production_receipt_sha256",
        )},
        "units": {
            "coordinates": "angstrom", "energy_kcal_per_mol": "kcal/mol",
            "force_mean": "kcal/mol/angstrom", "torque_mean": "kcal/mol/per_radian",
            "translation": "angstrom", "rotation_vector": "radians",
        },
        "counts": {"states": 2, "evaluations": 2, "events": 5, "steps": 1,
                   "candidate_runs": 1, "trials": 1, "actual_evaluator_calls": 3},
        "atom_mapping": {"atom_count": 3, "heavy_atom_indices": [0, 1]},
        "status": "Complete",
        "truncated_reason": None,
        "candidate_runs": [{
            "slot_index": 0, "status": "Succeeded", "observed_step_count": 1,
            "last_committed_state_id": 1, "final_evaluation_id": 1, "failure": None,
        }],
        "states": [
            {"state_id": 0, "slot_index": 0, "coordinates": [[-0.0, 1.0, 2.0], [3.0, 4.0, 5.0]]},
            {"state_id": 1, "slot_index": 0, "coordinates": [[0.0, 1.5, 2.0], [3.0, 4.0, 5.0]]},
        ],
        "evaluations": [
            {"evaluation_id": 0, "evaluated_state_id": 0, "slot_index": 0, "step_index": 0,
             "phase": "PreStep", "energy_kcal_per_mol": -1.5, "outcome": "Success"},
            {"evaluation_id": 1, "evaluated_state_id": 1, "slot_index": 0, "step_index": 0,
             "phase": "Final", "energy_kcal_per_mol": -2.0, "outcome": "Success"},
        ],
        "events": [
            {"sequence": 0, "kind": "RunStart", "slot_index": 0, "step_index": 0, "state_id": None},
            {"sequence": 1, "kind": "InitialState", "slot_index": 0, "step_index": 0, "state_id": 0},
            {"sequence": 2, "kind": "Evaluation", "slot_index": 0, "step_index": 0, "state_id": 0},
            {"sequence": 3, "kind": "Decision", "slot_index": 0, "step_index": 0, "state_id": 1},
            {"sequence": 4, "kind": "RunEnd", "slot_index": 0, "step_index": 0, "state_id": 1},
        ],
        "steps": [{
            "slot_index": 0, "step_index": 0, "evaluation_id": 0, "decision": "CommitUnconditional",
            "pre_state_id": 0, "proposed_state_id": 1, "committed_state_id": 1,
            "force_mean": [1.0, 2.0, 0.0], "torque_mean": [0.0, 0.0, 2.0],
            "translation": [0.0, 0.5, 0.0], "rotation_vector": [0.0, 0.0, 0.1], "error": None,
        }],
        "trials": [{
            "candidate_run_id": 0, "slot_index": 0, "step_index": 0, "trial_index": 0,
            "evaluator_call_index": 1, "alpha": 1.0, "energy_before": -1.5,
            "trial_energy": -2.0, "accepted": True, "rejection_reason": None,
        }],
    }


def _canonical(body):
    return json.dumps(body, allow_nan=False, ensure_ascii=True, separators=(",", ":"), sort_keys=False).encode("ascii")


def _text(body=None):
    body = _body() if body is None else body
    digest = hashlib.sha256(_canonical(body)).hexdigest()
    return _canonical({**body, "trajectory_sha256": digest}).decode("ascii")


def test_valid_envelope_round_trips_and_preserves_signed_zero():
    text = _text()
    decoded = decode_trajectory_envelope(text)
    assert decoded["trajectory_sha256"] == hashlib.sha256(_canonical(_body())).hexdigest()
    again = decode_trajectory_envelope(encode_trajectory_envelope(decoded))
    assert again == decoded
    # -0.0 is preserved as a float with the negative sign bit.
    raw = json.loads(text)
    assert str(raw["states"][0]["coordinates"][0][0]) == "-0.0"


@pytest.mark.parametrize("mutate", [
    lambda b: b.update(extra=1),
    lambda b: b["identity"].update(extra="0" * 64),
    lambda b: b["counts"].update(states=99),
    lambda b: b["events"][1].update(sequence=9),
    lambda b: b["steps"][0].update(pre_state_id=99),
    lambda b: b["evaluations"][0].update(evaluated_state_id=99),
    lambda b: b["states"][0]["coordinates"][0].__setitem__(0, float("nan")),
    lambda b: b.update(status="Unknown"),
])
def test_invalid_envelopes_are_rejected(mutate):
    body = _body()
    mutate(body)
    with pytest.raises((TrajectoryCodecError, ValueError)):
        decode_trajectory_envelope(_text(body))


def test_duplicate_keys_are_rejected():
    text = _text()
    dup = text.replace('"schema_id":', '"schema_id":"x","schema_id":', 1)
    with pytest.raises(TrajectoryCodecError):
        decode_trajectory_envelope(dup)


def test_digest_tamper_is_rejected():
    text = _text()
    tampered = text.replace('"trajectory_sha256":"', '"trajectory_sha256":"0', 1)
    with pytest.raises(TrajectoryCodecError):
        decode_trajectory_envelope(tampered)


def test_size_cap_is_enforced():
    with pytest.raises(TrajectoryCodecError):
        decode_trajectory_envelope(" " * (MAX_TRAJECTORY_BYTES + 1))


def test_legacy_trial_less_payload_decodes_but_require_trials_rejects():
    body = _body()
    body = {k: v for k, v in body.items() if k != "trials"}
    body["counts"] = {k: v for k, v in body["counts"].items() if k != "trials"}
    text = _text(body)
    decoded = decode_trajectory_envelope(text)
    assert decoded["trials"] == []
    with pytest.raises(TrajectoryCodecError):
        decode_trajectory_envelope(text, require_trials=True)
