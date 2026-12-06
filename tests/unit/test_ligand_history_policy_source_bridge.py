"""Generated metadata/source fixtures only; no installed/source/model/API reads."""
import dataclasses
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "source_bridge_fixture", ROOT / "tools/ligand_history_policy_source_bridge.py")
b = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = b
spec.loader.exec_module(b)

OLD = b"class ActiveBallLBFGS:\n    def initial_history(self, point):\n        return None\n"
ADD = b"\n    def reset_history_preserving_h0(self, point, history):\n        point = self._verified_point(point)\n        normalized = self._verified_history(history, point)\n        return self._history(point, (), normalized.h0_nm2_mol_per_kj)\n"
NEW = OLD + ADD
EPOCH, CONTEXT = "e" * 64, "c" * 64
ARGS = {"initial_h0_nm2_mol_per_kj": 1.0, "memory": 7}


def proof():
    return b._verify_delta(OLD, NEW, producer_bytes=len(OLD), producer_sha=b._sha(OLD),
                           consumer_bytes=len(NEW), consumer_sha=b._sha(NEW),
                           evidence_namespace="GENERATED_SOURCE_FIXTURE")


def producer(**updates):
    d = dict(schema="prepared_public_z_policy_binding/1", epoch_sha256=EPOCH,
             z_policy_sha256=CONTEXT, factory_arguments=ARGS.copy(),
             factory_generation=b.OLD_GENERATION,
             required_pinned_factory_source_sha256=b.PRODUCER_SHA,
             physical_authority=False)
    d.update(updates)
    return b._wire(d)


def fixture_binding(p=None, raw=None, args=None, context=CONTEXT):
    p, raw, args = p or proof(), raw or producer(), args or ARGS
    return b._make_consumer_binding(p, raw, b._sha(raw), EPOCH, context, args, fixture=True)


class SourceBridgeTests(unittest.TestCase):
    def test_fixture_keeps_both_source_roles_and_original_receipt(self):
        raw = producer()
        before = raw, b._sha(raw)
        value = fixture_binding(raw=raw)
        d = json.loads(value.document)
        self.assertEqual((raw, b._sha(raw)), before)
        self.assertEqual(d["producer_prepared_policy_binding_sha256"], before[1])
        self.assertEqual(d["producer_factory_source_sha256"], b.PRODUCER_SHA)
        self.assertEqual(d["consumer_factory_source_sha256"], b._sha(NEW))
        self.assertEqual(d["evidence_namespace"], "GENERATED_SOURCE_FIXTURE")
        for key in ("physical_authority", "loaded_code_attested", "factory_execution_attested",
                    "actual_API_qualified"):
            self.assertIs(d[key], False)

    def test_reconstructed_proof_revalidates_source_content(self):
        p = proof()
        reconstructed = b.SourceDeltaProof(p.document, p.sha256, p.evidence_namespace,
                                           bytes(p.producer_source), bytes(p.consumer_source))
        self.assertEqual(fixture_binding(p), fixture_binding(reconstructed))
        damaged = dataclasses.replace(reconstructed, consumer_source=NEW + b"#changed\n")
        with self.assertRaises(b.SourceBridgeRefusal):
            fixture_binding(damaged)

    def test_public_pins_reject_fixture(self):
        with self.assertRaises(b.SourceBridgeRefusal):
            b.verify_consumer_sources(OLD, NEW)
        p, raw = proof(), producer()
        with self.assertRaises(b.SourceBridgeRefusal):
            b.make_consumer_binding(p, raw, b._sha(raw), EPOCH, CONTEXT, ARGS)

    def test_private_cannot_mint_public_namespace_for_fixture(self):
        with self.assertRaises(b.SourceBridgeRefusal):
            b._verify_delta(OLD, NEW, producer_bytes=len(OLD), producer_sha=b._sha(OLD),
                            consumer_bytes=len(NEW), consumer_sha=b._sha(NEW),
                            evidence_namespace="PINNED_ADDITIVE_SOURCE_ONLY")

    def test_declared_exact_pins_without_actual_source_content_refused(self):
        p = proof()
        d = json.loads(p.document)
        d.update(producer_source=dict(bytes=b.PRODUCER_BYTES, sha256=b.PRODUCER_SHA),
                 consumer_source=dict(bytes=b.CONSUMER_BYTES, sha256=b.CONSUMER_SHA),
                 producer_ast_sha256=b.PRODUCER_AST_SHA,
                 consumer_ast_sha256=b.CONSUMER_AST_SHA,
                 evidence_namespace="PINNED_ADDITIVE_SOURCE_ONLY")
        raw = b._wire(d)
        forged = b.SourceDeltaProof(raw, b._sha(raw), "PINNED_ADDITIVE_SOURCE_ONLY", OLD, NEW)
        with self.assertRaises(b.SourceBridgeRefusal):
            b.make_consumer_binding(forged, producer(), b._sha(producer()), EPOCH, CONTEXT, ARGS)

    def test_recomputed_proof_wrong_roles_AST_namespace_or_extra_keys(self):
        p = proof()
        variants = [dict(producer_source={"bytes": len(OLD), "sha256": "a" * 64}),
                    dict(consumer_source={"bytes": len(NEW), "sha256": "b" * 64}),
                    dict(producer_ast_sha256="a" * 64), dict(consumer_ast_sha256="b" * 64),
                    dict(evidence_namespace="PINNED_ADDITIVE_SOURCE_ONLY"), dict(extra=True),
                    dict(producer_source={"bytes": float(len(OLD)), "sha256": b._sha(OLD)}),
                    dict(consumer_source={"bytes": True, "sha256": b._sha(NEW)}),
                    dict(producer_source={"bytes": len(OLD), "sha256": b._sha(OLD), "extra": 1})]
        for update in variants:
            with self.subTest(update=update):
                d = json.loads(p.document); d.update(update); raw = b._wire(d)
                forged = dataclasses.replace(p, document=raw, sha256=b._sha(raw))
                with self.assertRaises(b.SourceBridgeRefusal):
                    fixture_binding(forged)

    def test_source_byte_count_type_exact(self):
        for count in (float(len(OLD)), True):
            with self.subTest(count=count), self.assertRaises(b.SourceBridgeRefusal):
                b._verify_delta(OLD, NEW, producer_bytes=count, producer_sha=b._sha(OLD),
                                consumer_bytes=len(NEW), consumer_sha=b._sha(NEW),
                                evidence_namespace="GENERATED_SOURCE_FIXTURE")

    def test_original_nodes_or_reset_body_change_refused(self):
        for changed in (NEW.replace(b"return None", b"return 1"),
                        NEW.replace(b"history, point", b"point, history"),
                        NEW + b"\nEXTRA = True\n"):
            with self.subTest(changed=changed), self.assertRaises(b.SourceBridgeRefusal):
                b._verify_delta(OLD, changed, producer_bytes=len(OLD), producer_sha=b._sha(OLD),
                                consumer_bytes=len(changed), consumer_sha=b._sha(changed),
                                evidence_namespace="GENERATED_SOURCE_FIXTURE")

    def test_old_source_declaration_cannot_be_rewritten(self):
        raw = producer(required_pinned_factory_source_sha256=b.CONSUMER_SHA)
        with self.assertRaises(b.SourceBridgeRefusal):
            fixture_binding(raw=raw)

    def test_H0_epoch_context_and_argument_type_changes_refused(self):
        variants = [({**ARGS, "initial_h0_nm2_mol_per_kj": 1.1556}, EPOCH, CONTEXT),
                    ({**ARGS, "initial_h0_nm2_mol_per_kj": True}, EPOCH, CONTEXT),
                    (ARGS, "f" * 64, CONTEXT), (ARGS, EPOCH, "d" * 64)]
        for args, epoch, context in variants:
            with self.subTest(args=args, epoch=epoch, context=context):
                raw = producer()
                with self.assertRaises(b.SourceBridgeRefusal):
                    b._make_consumer_binding(proof(), raw, b._sha(raw), epoch, context, args,
                                             fixture=True)

    def test_old_receipt_scope_schema_extra_fields_and_duplicates_refused(self):
        for raw in (producer(physical_authority=True), producer(schema="new/1"),
                    producer(extra=1), producer()[:-1] + b',"physical_authority":false}'):
            with self.subTest(raw=raw), self.assertRaises(b.SourceBridgeRefusal):
                fixture_binding(raw=raw)

    def test_consumer_receipt_cannot_upgrade_scope(self):
        p, raw = proof(), producer()
        value = fixture_binding(p, raw)
        self.assertEqual(b._check_consumer_binding(value, p, raw, b._sha(raw), EPOCH,
                                                   CONTEXT, ARGS, fixture=True), value)
        d = json.loads(value.document); d["actual_API_qualified"] = True
        altered = dataclasses.replace(value, document=b._wire(d), sha256=b._sha(b._wire(d)))
        with self.assertRaises(b.SourceBridgeRefusal):
            b._check_consumer_binding(altered, p, raw, b._sha(raw), EPOCH,
                                      CONTEXT, ARGS, fixture=True)

    def test_raw_source_not_in_repr(self):
        self.assertNotIn("class ActiveBallLBFGS", repr(proof()))

    def test_new_external_helpers_never_call_factory_or_old_prepare(self):
        import ast
        path = ROOT / "artifacts/ligand-cpu-recovery-followup-20261013/nonconvergence-source-integration-01/consumer_bridge_helpers.py"
        tree = ast.parse(path.read_text())
        calls = [ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)]
        self.assertNotIn("prepare_z_policy", calls)
        self.assertFalse(any("prepare_active_ball_lbfgs" in value for value in calls))


if __name__ == "__main__":
    unittest.main()
