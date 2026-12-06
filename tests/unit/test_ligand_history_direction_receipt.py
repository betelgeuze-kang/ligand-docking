"""Own generated metadata cases only; no molecular policy imports."""
from dataclasses import dataclass, replace
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

PATH = Path(__file__).resolve().parents[2] / 'tools/ligand_history_direction_receipt.py'
SPEC = importlib.util.spec_from_file_location('_own_direction_receipts', PATH)
R = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = R
SPEC.loader.exec_module(R)


@dataclass(frozen=True)
class Policy:
    sha256: str = '1' * 64
    dimension: int = 4


@dataclass(frozen=True)
class Point:
    sha256: str = '2' * 64
    context_sha256: str = '1' * 64
    active: bool = False
    gradient_kj_mol_nm: tuple = (1.0, 2.0, 0.0, 0.0)
    work_gradient_kj_mol_nm: tuple = (1.0, 2.0, 0.0, 0.0)


@dataclass(frozen=True)
class History:
    sha256: str = '3' * 64
    context_sha256: str = '1' * 64
    anchor_point_sha256: str = '2' * 64
    anchor_active: bool = False
    pairs: tuple = ('synthetic_pair_marker',)
    h0_nm2_mol_per_kj: float = 2.0


@dataclass(frozen=True)
class Direction:
    context_sha256: str = '1' * 64
    point_sha256: str = '2' * 64
    history_sha256: str = '3' * 64
    active: bool = False
    history_size: int = 1
    h0_nm2_mol_per_kj: float = 2.0
    used_history: bool = True
    fallback_reason: str | None = None
    status: str = 'DIRECTION'
    direction_nm: tuple = (-2.0, -4.0, 0.0, 0.0)
    gradient_dot_direction_kj_mol: float = -10.0


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.policy, self.point, self.history, self.direction = Policy(), Point(), History(), Direction()
        self.kwargs = dict(types=SimpleNamespace(z_policy=Policy, ball_point=Point,
                           history=History, direction=Direction),
                           state_binding_sha256='4' * 64,
                           native_direction_nm=self.direction.direction_nm)

    def make(self, **changes):
        return R.make_direction_receipt(changes.get('policy', self.policy),
               changes.get('point', self.point), changes.get('history', self.history),
               changes.get('direction', self.direction), **(self.kwargs | changes.get('kwargs', {})))

    def test_canonical_roundtrip_and_no_authority(self):
        receipt = self.make()
        checked = R.check_direction_receipt(receipt, self.policy, self.point, self.history,
                                           self.direction, **self.kwargs)
        self.assertIs(checked, receipt)
        doc = json.loads(receipt.document)
        self.assertTrue(doc['used_history'])
        self.assertEqual(doc['h0_nm2_mol_per_kj_hex'], (2.0).hex())
        for name in ('physical_authority', 'budget_authority', 'same_coordinate_admission',
                     'raw_force_convergence_qualified', 'loaded_code_attested_by_this_receipt',
                     'durable_storage_proven_by_this_receipt', 'inverse_mapping_proven_by_this_receipt'):
            self.assertIs(doc[name], False)

    def test_stale_direction_rejected_after_history_change(self):
        history = replace(self.history, sha256='5' * 64, pairs=())
        with self.assertRaises(R.DirectionReceiptRefusal):
            self.make(history=history)

    def test_old_receipt_rejected_for_fresh_history_and_search(self):
        receipt = self.make()
        history = replace(self.history, sha256='5' * 64, pairs=())
        direction = replace(self.direction, history_sha256=history.sha256,
                            history_size=0, used_history=False)
        with self.assertRaises(R.DirectionReceiptRefusal):
            R.check_direction_receipt(receipt, self.policy, self.point, history, direction,
                                      **(self.kwargs | {'state_binding_sha256': '6' * 64}))

    def test_state_or_inverse_vector_change_rejects_receipt(self):
        receipt = self.make()
        for change in ({'state_binding_sha256': '6' * 64},
                       {'native_direction_nm': (-1.0, -4.0, 0.0, 0.0)}):
            with self.subTest(change=change), self.assertRaises(R.DirectionReceiptRefusal):
                R.check_direction_receipt(receipt, self.policy, self.point, self.history,
                                          self.direction, **(self.kwargs | change))

    def test_false_history_use_or_h0_or_count_rejected(self):
        for change in ({'used_history': False}, {'used_history': 1}, {'history_size': True},
                       {'history_size': 0}, {'h0_nm2_mol_per_kj': 1.0},
                       {'h0_nm2_mol_per_kj': True}):
            with self.subTest(change=change), self.assertRaises(R.DirectionReceiptRefusal):
                self.make(direction=replace(self.direction, **change))

    def test_fallback_is_recorded_separately_from_retained_pairs(self):
        direction = replace(self.direction, used_history=False, fallback_reason='NON_DESCENT_TWO_LOOP')
        doc = json.loads(self.make(direction=direction).document)
        self.assertEqual(doc['history_size'], 1)
        self.assertIs(doc['used_history'], False)
        self.assertEqual(doc['fallback_reason'], 'NON_DESCENT_TWO_LOOP')

    def test_changed_slope_nondescent_zero_or_bad_vector_refused(self):
        for change in ({'gradient_dot_direction_kj_mol': -9.0}, {'status': 'ZERO_WORK_GRADIENT'},
                       {'direction_nm': (2.0, 4.0, 0.0, 0.0)},
                       {'direction_nm': (-2.0, -4.0, float('nan'), 0.0)},
                       {'direction_nm': (-2.0, -4.0)}):
            with self.subTest(change=change), self.assertRaises(R.DirectionReceiptRefusal):
                self.make(direction=replace(self.direction, **change))

    def test_document_tamper_even_with_new_hash_refused(self):
        receipt = self.make()
        document = json.loads(receipt.document)
        document['physical_authority'] = True
        raw = json.dumps(document, sort_keys=True, separators=(',', ':')).encode()
        forged = R.HistoryDirectionReceipt(raw, hashlib.sha256(raw).hexdigest())
        with self.assertRaises(R.DirectionReceiptRefusal):
            R.check_direction_receipt(forged, self.policy, self.point, self.history,
                                      self.direction, **self.kwargs)


if __name__ == '__main__':
    unittest.main()
