"""Source-only producer/consumer provenance for the history reset candidate.

This module neither imports a policy nor calls its factories.  Receipts are
declarations and byte/AST checks, never loaded-code or physical authority.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
import hashlib
import json
import math

PRODUCER_BYTES = 28687
PRODUCER_SHA = "77a7ba2223fced69513c250f9e7ce85708af69d0b5cca2a4d375743b204227d8"
CONSUMER_BYTES = 28921
CONSUMER_SHA = "ec01cb4036b0cb3332f505ae5911b7f71187974f3624e573855fb735dc261dff"
PRODUCER_AST_SHA = "180fbda50d5f207e1d388cbdbec71c4aec7241d18aceba13c90f3ea9ea936cc1"
CONSUMER_AST_SHA = "d3e508c18b8762de37ccaa7b44d93bb118a5ce962828a4065c89878ada431f21"
METHOD_AST_SHA = "f80d768ac50c9b951f54d46fed988d54bd6ee2f8bf256137bc565ceeb31829e9"
METHOD = "reset_history_preserving_h0"
OLD_GENERATION = "public factory called in this helper with declared complete options and normalized H0"


class SourceBridgeRefusal(ValueError):
    pass


def _need(condition, message):
    if not condition:
        raise SourceBridgeRefusal(message)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _digest(value):
    _need(type(value) is str and len(value) == 64
          and all(c in "0123456789abcdef" for c in value), "SHA256 shape")
    return value


def _plain(value):
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float:
        _need(math.isfinite(value), "nonfinite metadata")
        return value
    if type(value) is list:
        return [_plain(v) for v in value]
    _need(type(value) is dict and all(type(k) is str for k in value), "plain metadata")
    return {k: _plain(v) for k, v in value.items()}


def _wire(value):
    return json.dumps(_plain(value), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def _json(raw, expected_sha):
    _need(type(raw) is bytes and _sha(raw) == _digest(expected_sha), "document pin")

    def pairs(items):
        result = {}
        for key, value in items:
            _need(key not in result, "duplicate JSON key")
            result[key] = value
        return result

    try:
        document = json.loads(raw.decode("ascii"), object_pairs_hook=pairs,
                              parse_constant=lambda value: (_ for _ in ()).throw(
                                  SourceBridgeRefusal("nonfinite JSON")))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise SourceBridgeRefusal("invalid JSON") from exc
    _need(type(document) is dict and _wire(document) == raw, "canonical document")
    return document


def _ast_sha(node):
    return _sha(ast.dump(node, include_attributes=False).encode("utf-8"))


@dataclass(frozen=True, slots=True)
class SourceDeltaProof:
    document: bytes
    sha256: str
    evidence_namespace: str
    producer_source: bytes = field(repr=False)
    consumer_source: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class PolicyConsumerBinding:
    document: bytes
    sha256: str
    producer_prepared_policy_binding_sha256: str
    consumer_source_sha256: str
    z_policy_sha256: str


def _verify_delta(producer, consumer, *, producer_bytes, producer_sha,
                  consumer_bytes, consumer_sha, evidence_namespace,
                  producer_ast_sha=None, consumer_ast_sha=None):
    """Private generated-source fixture seam; public pins cannot be overridden."""
    _need(type(producer_bytes) is int and producer_bytes > 0
          and type(consumer_bytes) is int and consumer_bytes > 0, "exact integer source bytes")
    _digest(producer_sha)
    _digest(consumer_sha)
    _need(type(evidence_namespace) is str
          and evidence_namespace in ("PINNED_ADDITIVE_SOURCE_ONLY", "GENERATED_SOURCE_FIXTURE"),
          "source namespace")
    if evidence_namespace == "PINNED_ADDITIVE_SOURCE_ONLY":
        _need((producer_bytes, producer_sha, consumer_bytes, consumer_sha,
               producer_ast_sha, consumer_ast_sha) ==
              (PRODUCER_BYTES, PRODUCER_SHA, CONSUMER_BYTES, CONSUMER_SHA,
               PRODUCER_AST_SHA, CONSUMER_AST_SHA), "pinned namespace requires fixed actual roles")
    _need(type(producer) is bytes and len(producer) == producer_bytes
          and _sha(producer) == producer_sha, "producer source pin")
    _need(type(consumer) is bytes and len(consumer) == consumer_bytes
          and _sha(consumer) == consumer_sha, "consumer source pin")
    old, new = ast.parse(producer.decode("utf-8")), ast.parse(consumer.decode("utf-8"))
    old_ast, new_ast = _ast_sha(old), _ast_sha(new)
    _need(producer_ast_sha is None or old_ast == producer_ast_sha, "producer AST")
    _need(consumer_ast_sha is None or new_ast == consumer_ast_sha, "consumer AST")
    classes = [n for n in new.body if isinstance(n, ast.ClassDef)
               and n.name == "ActiveBallLBFGS"]
    _need(len(classes) == 1, "unique policy class")
    selected = classes[0]
    added = [n for n in selected.body if isinstance(n, ast.FunctionDef) and n.name == METHOD]
    _need(len(added) == 1 and _ast_sha(added[0]) == METHOD_AST_SHA, "exact reset addition")
    selected.body.remove(added[0])
    _need(ast.dump(new, include_attributes=False) == ast.dump(old, include_attributes=False),
          "all producer nodes unchanged")
    document = dict(schema="history_policy_additive_source_delta/1",
                    producer_source=dict(bytes=producer_bytes, sha256=producer_sha),
                    consumer_source=dict(bytes=consumer_bytes, sha256=consumer_sha),
                    producer_ast_sha256=old_ast, consumer_ast_sha256=new_ast,
                    reset_method_ast_sha256=METHOD_AST_SHA,
                    original_AST_preserved=True, evidence_namespace=evidence_namespace,
                    loaded_code_attested=False, actual_API_qualified=False,
                    physical_authority=False)
    raw = _wire(document)
    return SourceDeltaProof(raw, _sha(raw), evidence_namespace, producer, consumer)


def verify_consumer_sources(producer_source, consumer_source):
    return _verify_delta(producer_source, consumer_source,
                         producer_bytes=PRODUCER_BYTES, producer_sha=PRODUCER_SHA,
                         consumer_bytes=CONSUMER_BYTES, consumer_sha=CONSUMER_SHA,
                         producer_ast_sha=PRODUCER_AST_SHA, consumer_ast_sha=CONSUMER_AST_SHA,
                         evidence_namespace="PINNED_ADDITIVE_SOURCE_ONLY")


def check_producer_receipt(document, expected_sha, epoch_sha, factory_arguments):
    """Validate the OLD immutable receipt; never replace its source declaration."""
    old = _json(document, expected_sha)
    _need(set(old) == {"schema", "epoch_sha256", "z_policy_sha256", "factory_arguments",
                      "factory_generation", "required_pinned_factory_source_sha256",
                      "physical_authority"}, "producer receipt fields")
    _need(old["schema"] == "prepared_public_z_policy_binding/1"
          and old["epoch_sha256"] == _digest(epoch_sha)
          and old["required_pinned_factory_source_sha256"] == PRODUCER_SHA
          and old["factory_generation"] == OLD_GENERATION
          and old["physical_authority"] is False, "old producer provenance")
    _digest(old["z_policy_sha256"])
    _need(type(old["factory_arguments"]) is dict and type(factory_arguments) is dict
          and _wire(old["factory_arguments"]) == _wire(factory_arguments),
          "original factory arguments")
    return old


def _make_consumer_binding(proof, producer_document, producer_sha, epoch_sha,
                           consumer_policy_sha, factory_arguments, *, fixture=False):
    _need(type(proof) is SourceDeltaProof, "typed source proof")
    _need(type(proof.document) is bytes and type(proof.sha256) is str
          and type(proof.evidence_namespace) is str
          and type(proof.producer_source) is bytes and type(proof.consumer_source) is bytes,
          "primitive source proof with retained source bytes")
    source = _json(proof.document, proof.sha256)
    _need(set(source) == {"schema", "producer_source", "consumer_source",
                         "producer_ast_sha256", "consumer_ast_sha256",
                         "reset_method_ast_sha256", "original_AST_preserved",
                         "evidence_namespace", "loaded_code_attested",
                         "actual_API_qualified", "physical_authority"}, "source proof fields")
    _need(source["schema"] == "history_policy_additive_source_delta/1"
          and source["reset_method_ast_sha256"] == METHOD_AST_SHA, "source proof method")
    for name in ("producer_source", "consumer_source"):
        info = source[name]
        _need(type(info) is dict and set(info) == {"bytes", "sha256"}
              and type(info["bytes"]) is int and info["bytes"] > 0, "source byte roles")
        _digest(info["sha256"])
    if fixture:
        _need(proof.evidence_namespace == "GENERATED_SOURCE_FIXTURE", "fixture namespace")
        expected_proof = _verify_delta(
            proof.producer_source, proof.consumer_source,
            producer_bytes=source["producer_source"]["bytes"],
            producer_sha=source["producer_source"]["sha256"],
            consumer_bytes=source["consumer_source"]["bytes"],
            consumer_sha=source["consumer_source"]["sha256"],
            evidence_namespace="GENERATED_SOURCE_FIXTURE")
    else:
        _need(proof.evidence_namespace == "PINNED_ADDITIVE_SOURCE_ONLY"
              and source["producer_source"] == {"bytes": PRODUCER_BYTES, "sha256": PRODUCER_SHA}
              and source["consumer_source"] == {"bytes": CONSUMER_BYTES, "sha256": CONSUMER_SHA}
              and source["producer_ast_sha256"] == PRODUCER_AST_SHA
              and source["consumer_ast_sha256"] == CONSUMER_AST_SHA, "exact public source bridge")
        expected_proof = verify_consumer_sources(proof.producer_source, proof.consumer_source)
    _need(proof.document == expected_proof.document and proof.sha256 == expected_proof.sha256
          and proof.evidence_namespace == expected_proof.evidence_namespace,
          "source proof does not match revalidated source content")
    _need(source["evidence_namespace"] == proof.evidence_namespace
          and source["original_AST_preserved"] is True
          and source["loaded_code_attested"] is False
          and source["actual_API_qualified"] is False
          and source["physical_authority"] is False, "source proof scope")
    old = check_producer_receipt(producer_document, producer_sha, epoch_sha, factory_arguments)
    _need(old["z_policy_sha256"] == _digest(consumer_policy_sha), "same numerical context")
    document = dict(schema="restored_z_policy_consumer_binding/1",
                    producer_prepared_policy_binding_sha256=producer_sha,
                    producer_factory_source_sha256=PRODUCER_SHA,
                    consumer_factory_source_sha256=source["consumer_source"]["sha256"],
                    additive_source_delta_sha256=proof.sha256,
                    epoch_sha256=epoch_sha, z_policy_sha256=consumer_policy_sha,
                    original_factory_arguments_sha256=_sha(_wire(factory_arguments)),
                    original_producer_receipt_preserved=True,
                    evidence_namespace=proof.evidence_namespace,
                    consumer_factory_call="ADMITTED_OWNER_CALL_OUTSIDE_SOURCE_BRIDGE_REQUIRED",
                    factory_execution_attested=False, loaded_code_attested=False,
                    actual_API_qualified=False, physical_authority=False)
    raw = _wire(document)
    return PolicyConsumerBinding(raw, _sha(raw), producer_sha,
                                 source["consumer_source"]["sha256"], consumer_policy_sha)


def make_consumer_binding(proof, producer_document, producer_sha, epoch_sha,
                          consumer_policy_sha, factory_arguments):
    return _make_consumer_binding(proof, producer_document, producer_sha, epoch_sha,
                                  consumer_policy_sha, factory_arguments)


def _check_consumer_binding(binding, proof, producer_document, producer_sha,
                            epoch_sha, consumer_policy_sha, factory_arguments, *, fixture=False):
    _need(type(binding) is PolicyConsumerBinding, "typed consumer binding")
    _need(type(binding.document) is bytes
          and all(type(value) is str for value in
                  (binding.sha256, binding.producer_prepared_policy_binding_sha256,
                   binding.consumer_source_sha256, binding.z_policy_sha256)),
          "primitive consumer receipt fields")
    expected = _make_consumer_binding(proof, producer_document, producer_sha,
                                      epoch_sha, consumer_policy_sha, factory_arguments,
                                      fixture=fixture)
    _need(binding == expected, "consumer receipt changed")
    return expected


def check_consumer_binding(binding, proof, producer_document, producer_sha,
                           epoch_sha, consumer_policy_sha, factory_arguments):
    return _check_consumer_binding(binding, proof, producer_document, producer_sha,
                                   epoch_sha, consumer_policy_sha, factory_arguments)
