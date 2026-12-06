"""Bind a public policy direction to its exact history for a future owner.

This module imports no policy and computes no direction. Its canonical records
are integrity metadata, not signatures, durable-storage proof, imported-code
attestation, molecular validation, physical admission, or a budget capability.
The existing consumer's state/search checks and owner hooks remain necessary.
"""
from dataclasses import dataclass
import hashlib
import json
import math
import re


class DirectionReceiptRefusal(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class HistoryDirectionReceipt:
    document: bytes
    sha256: str


def _need(condition, message):
    if not condition:
        raise DirectionReceiptRefusal(message)


def _digest(value):
    _need(type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value) is not None,
          'exact lowercase SHA256 required')
    return value


def _number(value, *, positive=False):
    _need(type(value) is float and math.isfinite(value)
          and (not positive or value > 0.0), 'finite exact float required')
    return value


def _vector(value, dimension):
    _need(type(value) is tuple and len(value) == dimension, 'dimension-complete immutable vector required')
    return tuple(_number(item) for item in value)


def _wire(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=True, allow_nan=False).encode('ascii')


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def make_direction_receipt(z_policy, point, history, direction, *, types,
                           state_binding_sha256, native_direction_nm):
    """Record exact public direction metadata after the consumer's checks.

``types`` must come from the qualified caller, as in the existing consumer.
This function does not authenticate the caller, validate all curvature pairs,
redo the two-loop recursion, or prove the supplied inverse metric mapping.
"""
    try:
        _need(type(z_policy) is types.z_policy and type(point) is types.ball_point
              and type(history) is types.history and type(direction) is types.direction,
              'qualified caller type roster required')
        dimension = z_policy.dimension
        _need(type(dimension) is int and 3 <= dimension <= 1024, 'bounded exact dimension required')
        context = _digest(z_policy.sha256)
        point_sha = _digest(point.sha256)
        history_sha = _digest(history.sha256)
        state_sha = _digest(state_binding_sha256)
        _need(point.context_sha256 == history.context_sha256 == direction.context_sha256 == context,
              'direction context mismatch')
        _need(history.anchor_point_sha256 == direction.point_sha256 == point_sha
              and direction.history_sha256 == history_sha, 'direction point/history mismatch')
        _need(type(point.active) is bool and type(history.anchor_active) is bool
              and type(direction.active) is bool
              and history.anchor_active is point.active and direction.active is point.active,
              'exact active mode mismatch')
        _need(type(history.pairs) is tuple and len(history.pairs) <= 32,
              'bounded history tuple required')
        count = len(history.pairs)
        _need(type(direction.history_size) is int and direction.history_size == count,
              'direction history count mismatch')
        h0 = _number(history.h0_nm2_mol_per_kj, positive=True)
        direction_h0 = _number(direction.h0_nm2_mol_per_kj, positive=True)
        _need(h0.hex() == direction_h0.hex(), 'direction H0 mismatch')
        reason = direction.fallback_reason
        _need(reason is None or (type(reason) is str and reason in
              ('NON_DESCENT_TWO_LOOP', 'NONFINITE_TWO_LOOP')), 'unsupported direction fallback')
        _need(type(direction.used_history) is bool
              and direction.used_history is (bool(count) and reason is None),
              'actual history use/fallback mismatch')
        _need(type(direction.status) is str and direction.status == 'DIRECTION',
              'strict-descent direction required; zero is not convergence')
        vector = _vector(direction.direction_nm, dimension)
        native = _vector(native_direction_nm, dimension)
        raw_gradient = _vector(point.gradient_kj_mol_nm, dimension)
        work_gradient = _vector(point.work_gradient_kj_mol_nm, dimension)
        raw_slope = math.fsum(_number(g * d) for g, d in zip(raw_gradient, vector))
        work_slope = math.fsum(_number(g * d) for g, d in zip(work_gradient, vector))
        declared_slope = _number(direction.gradient_dot_direction_kj_mol)
        _need(math.isfinite(raw_slope) and math.isfinite(work_slope)
              and raw_slope < 0.0 and work_slope < 0.0
              and raw_slope.hex() == declared_slope.hex(), 'exact finite strict-descent slope mismatch')
    except (AttributeError, TypeError, OverflowError) as exc:
        raise DirectionReceiptRefusal('malformed public direction inputs') from exc
    document = {
        'schema': 'history_direction_provenance/1',
        'state_binding_sha256': state_sha,
        'policy_context_sha256': context,
        'point_sha256': point_sha,
        'history_sha256': history_sha,
        'dimension': dimension,
        'active': point.active,
        'history_size': count,
        'h0_nm2_mol_per_kj_hex': h0.hex(),
        'used_history': direction.used_history,
        'fallback_reason': reason,
        'status': direction.status,
        'gradient_dot_direction_kj_mol_hex': raw_slope.hex(),
        'work_gradient_dot_direction_kj_mol_hex': work_slope.hex(),
        'direction_z_hex': [item.hex() for item in vector],
        'direction_native_hex': [item.hex() for item in native],
        'physical_authority': False,
        'budget_authority': False,
        'same_coordinate_admission': False,
        'raw_force_convergence_qualified': False,
        'loaded_code_attested_by_this_receipt': False,
        'durable_storage_proven_by_this_receipt': False,
        'inverse_mapping_proven_by_this_receipt': False,
    }
    raw = _wire(document)
    return HistoryDirectionReceipt(raw, _sha(raw))


def check_direction_receipt(receipt, z_policy, point, history, direction, *, types,
                            state_binding_sha256, native_direction_nm):
    """Reject stale or changed metadata against the current checked search."""
    _need(type(receipt) is HistoryDirectionReceipt and type(receipt.document) is bytes,
          'typed immutable direction receipt required')
    _need(len(receipt.document) <= 262144, 'bounded direction receipt required')
    _need(_digest(receipt.sha256) == _sha(receipt.document), 'direction receipt digest mismatch')
    expected = make_direction_receipt(
        z_policy, point, history, direction, types=types,
        state_binding_sha256=state_binding_sha256, native_direction_nm=native_direction_nm)
    _need(receipt == expected, 'direction receipt differs from current search')
    return receipt
