"""Independent Wave-7 QA: native scorer worker boundary tests.

All tests are synthetic.  The production entry point is exercised only with
``_run_worker`` monkeypatched, and the terms validation is exercised with a
synthetic mapping; no real scorer, native extension or CASF file is touched.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_worker as worker

SHA = ["%064x" % (index + 1) for index in range(16)]

FLOAT_FIELDS = (
    "typed_vdw",
    "electrostatics",
    "directional_hbond",
    "hydrophobic_contact",
    "desolvation_proxy",
    "torsion_energy",
    "ligand_strain",
    "weak_pocket_prior",
    "total_score",
)
TERM_VALUES = {
    "typed_vdw": 1.0,
    "electrostatics": 2.0,
    "directional_hbond": 0.5,
    "hydrophobic_contact": -0.25,
    "desolvation_proxy": 0.125,
    "torsion_energy": 0.0,
    "ligand_strain": 0.75,
    "weak_pocket_prior": -0.5,
}
TERM_VALUES["total_score"] = sum(
    TERM_VALUES[name] for name in TERM_VALUES if name != "total_score"
)
COUNT_FIELDS = (
    "receptor_candidate_pair_count",
    "ligand_pair_count",
    "hbond_count",
    "hydrophobic_contact_count",
    "buried_polar_count",
)
IDENTITIES = {
    "proposal_fingerprint_sha256": SHA[0],
    "authority_input_receipt_sha256": SHA[1],
    "context_fingerprint_sha256": SHA[2],
    "config_fingerprint_sha256": SHA[3],
    "backend_receipt_sha256": SHA[4],
}


def _terms_document(**overrides: object) -> dict[str, object]:
    doc: dict[str, object] = {
        "schema_id": worker._SCORER_V1_TERMS_SCHEMA_ID,
        "score_id": worker._SCORER_V1_SCORE_ID,
        **IDENTITIES,
        **{name: TERM_VALUES[name] for name in FLOAT_FIELDS},
        **{
            f"{name}_binary64_hex": float.hex(TERM_VALUES[name])
            for name in FLOAT_FIELDS
        },
        **{name: index + 1 for index, name in enumerate(COUNT_FIELDS)},
        "calibrated": False,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    doc.update(overrides)
    projection = {
        "schema_id": doc["schema_id"],
        "score_id": doc["score_id"],
        **{name: doc[name] for name in IDENTITIES},
        **{
            f"{name}_binary64_hex": doc[f"{name}_binary64_hex"] for name in FLOAT_FIELDS
        },
        **{name: doc[name] for name in COUNT_FIELDS},
        "calibrated": False,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    doc["receipt_sha256"] = worker._sha256_json(projection)
    return doc


def _verify(doc: Mapping[str, object]) -> str:
    return worker._verify_terms_document(
        doc,
        proposal_fingerprint_sha256=IDENTITIES["proposal_fingerprint_sha256"],
        context_fingerprint_sha256=IDENTITIES["context_fingerprint_sha256"],
        config_fingerprint_sha256=IDENTITIES["config_fingerprint_sha256"],
        backend_receipt_sha256=IDENTITIES["backend_receipt_sha256"],
        authority_input_receipt_sha256=IDENTITIES["authority_input_receipt_sha256"],
    )


def _error_code(callable_obj, *args, **kwargs) -> str:
    with pytest.raises(worker.NativeScorerWorkerError) as info:
        callable_obj(*args, **kwargs)
    return info.value.code


# ---------------------------------------------------------------------------
# Module hygiene and production entry
# ---------------------------------------------------------------------------


def test_worker_imports_only_standard_library_at_module_level() -> None:
    source = Path(worker.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {
        "__future__",
        "hashlib",
        "importlib",
        "json",
        "math",
        "collections",
        "typing",
    }
    forbidden = {"torch", "rdkit", "numpy", "scorer_v1", "betelgeuze_engine_v2_native"}
    assert not (imported & forbidden)


def test_worker_constants_are_pinned() -> None:
    assert worker.WORKER_MODULE == (
        "betelgeuze_engine_v2.docking.external_real_scorer_worker"
    )
    assert worker.WORKER_ATTR == "score_pose"
    assert worker.WORKER_REQUEST_CONTRACT == "r7-sf1-native-scorer-worker-request/1.0.0"
    assert worker.WORKER_RESPONSE_CONTRACT == (
        "r7-sf1-native-scorer-worker-response/1.0.0"
    )
    assert tuple(worker.FORBIDDEN_WORKER_NAME_FRAGMENTS) == (
        "mock",
        "fake",
        "synthetic",
        "stub",
        "dummy",
    )


def test_score_pose_always_uses_approved_import_and_file_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    sentinel = {"sentinel": True}

    def fake_run(payload: object, **kwargs: object) -> dict[str, object]:
        captured["payload"] = payload
        captured["kwargs"] = kwargs
        return sentinel

    monkeypatch.setattr(worker, "_run_worker", fake_run)
    result = worker.score_pose({"contract": "synthetic"})  # type: ignore[arg-type]
    assert result is sentinel
    kwargs = captured["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs == {"scorer_module": None, "verify_files": True}
    assert captured["payload"] == {"contract": "synthetic"}


def test_worker_resolves_scorer_only_through_connector_constant() -> None:
    source = Path(worker.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    import_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "import_module"
    ]
    assert import_calls, "worker must import the scorer lazily"
    for call in import_calls:
        assert len(call.args) == 1
        argument = call.args[0]
        assert isinstance(argument, ast.Name)
        assert argument.id == "REAL_SCORER_MODULE"
    assert "os.environ" not in source
    assert "getenv" not in source


# ---------------------------------------------------------------------------
# Synthetic test seam and request validation
# ---------------------------------------------------------------------------


def test_run_worker_rejects_injected_scorer_when_verification_enabled() -> None:
    code = _error_code(
        worker._run_worker,
        {},
        scorer_module=object(),
        verify_files=True,
    )
    assert code == "WORKER_MODE_INVALID"


def test_run_worker_rejects_disabled_verification_without_injected_scorer() -> None:
    code = _error_code(
        worker._run_worker,
        {},
        scorer_module=None,
        verify_files=False,
    )
    assert code == "WORKER_MODE_INVALID"


def test_run_worker_requires_mapping_payload() -> None:
    code = _error_code(
        worker._run_worker,
        [],
        scorer_module=object(),
        verify_files=False,
    )
    assert code == "WORKER_REQUEST_INVALID"


def test_run_worker_rejects_unknown_request_contract() -> None:
    code = _error_code(
        worker._run_worker,
        {"contract": "not-the-contract"},
        scorer_module=object(),
        verify_files=False,
    )
    assert code == "WORKER_REQUEST_CONTRACT_UNSUPPORTED"


def test_expected_identity_tuple_defaults_and_validation() -> None:
    from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter

    assert worker._expected_identity_tuple(None) == (
        adapter.EXPECTED_SCORER_SOURCE_SHA256,
        adapter.EXPECTED_NATIVE_EXTENSION_SHA256,
        adapter.EXPECTED_CARGO_LOCK_SHA256,
    )
    custom = (SHA[5], SHA[6], SHA[7])
    assert worker._expected_identity_tuple(custom) == custom
    for bad in (
        ("short", SHA[6], SHA[7]),
        (SHA[5], "F" * 64, SHA[7]),
        (SHA[5], SHA[6], SHA[7], SHA[8]),
        "not-a-tuple",
    ):
        code = _error_code(worker._expected_identity_tuple, bad)
        assert code == "WORKER_IDENTITY_INVALID"


def test_injected_scorer_module_must_pass_no_identity_checks_here() -> None:
    # A full scorer call needs a reviewed pin/context and is deliberately not
    # exercised; this only pins the fail-closed mode contract above.
    with pytest.raises(worker.NativeScorerWorkerError) as info:
        worker._run_worker({}, scorer_module=None, verify_files=False)
    assert info.value.code == "WORKER_MODE_INVALID"


# ---------------------------------------------------------------------------
# Returned terms validation
# ---------------------------------------------------------------------------


def test_bound_terms_document_is_accepted() -> None:
    doc = _terms_document()
    receipt = _verify(doc)
    assert receipt == doc["receipt_sha256"]
    assert len(receipt) == 64


@pytest.mark.parametrize(
    "field",
    (
        "proposal_fingerprint_sha256",
        "authority_input_receipt_sha256",
        "context_fingerprint_sha256",
        "config_fingerprint_sha256",
        "backend_receipt_sha256",
    ),
)
def test_tampered_identity_fingerprint_is_rejected(field: str) -> None:
    doc = _terms_document(**{field: SHA[9]})
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"


def test_tampered_total_or_term_value_is_rejected() -> None:
    doc = _terms_document(typed_vdw=1.5)
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"
    doc = _terms_document(total_score=TERM_VALUES["total_score"] + 1.0)
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"
    doc = _terms_document(
        typed_vdw=1.0,
        typed_vdw_binary64_hex=float.hex(1.5),
    )
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"


def test_tampered_receipt_schema_and_flags_are_rejected() -> None:
    doc = _terms_document()
    doc["receipt_sha256"] = SHA[10]
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"
    doc = _terms_document(schema_id="betelgeuze.unknown/1.0.0")
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"
    doc = _terms_document(score_id="betelgeuze.unknown/1.0.0")
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"
    for flag in ("calibrated", "scientifically_validated", "claim_safe"):
        doc = _terms_document(**{flag: True})
        assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"


def test_tampered_counts_and_nonfinite_terms_are_rejected() -> None:
    doc = _terms_document(receptor_candidate_pair_count=-1)
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"
    doc = _terms_document(receptor_candidate_pair_count=True)
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"
    doc = _terms_document(typed_vdw=float("nan"), typed_vdw_binary64_hex="nan")
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"
    doc = _terms_document()
    del doc["ligand_pair_count"]
    assert _error_code(_verify, doc) == "WORKER_RETURN_CONTRACT_VIOLATION"


def test_terms_document_requires_canonical_mapping_form() -> None:
    assert _error_code(worker._terms_document, object()) == (
        "WORKER_RETURN_CONTRACT_VIOLATION"
    )

    class BadTerms:
        def to_dict(self) -> object:
            return ["not", "a", "mapping"]

    assert _error_code(worker._terms_document, BadTerms()) == (
        "WORKER_RETURN_CONTRACT_VIOLATION"
    )


def test_validate_terms_against_context_uses_authority_and_receipt_identity() -> None:
    terms_doc = _terms_document()

    class Terms:
        def to_dict(self) -> dict[str, object]:
            return dict(terms_doc)

    result = worker._validate_terms_against_context(
        terms=Terms(),
        external_proposal=SimpleNamespace(
            proposal_fingerprint_sha256=IDENTITIES["proposal_fingerprint_sha256"]
        ),
        context=SimpleNamespace(
            fingerprint_sha256=IDENTITIES["context_fingerprint_sha256"]
        ),
        authority=SimpleNamespace(
            input_receipt_sha256=IDENTITIES["authority_input_receipt_sha256"]
        ),
        pin=SimpleNamespace(
            scorer_config_sha256=IDENTITIES["config_fingerprint_sha256"]
        ),
        receipt=SimpleNamespace(receipt_sha256=IDENTITIES["backend_receipt_sha256"]),
        verify_files=False,
    )
    assert result == terms_doc


# ---------------------------------------------------------------------------
# Proposal / payload serialization boundaries
# ---------------------------------------------------------------------------


def test_proposal_document_rejects_non_float64_coordinates() -> None:
    proposal = SimpleNamespace(
        candidate_id="1gpk_159",
        coordinates=[[0.0, 0.0, 0.0]],
        torsion_angles=None,
    )
    assert _error_code(worker.proposal_document, proposal) == ("WORKER_REQUEST_INVALID")

    class FakeCoordinates:
        dtype = "torch.float32"

        def tolist(self) -> list[list[float]]:
            return [[0.0, 0.0, 0.0]]

    proposal = SimpleNamespace(
        candidate_id="1gpk_159",
        coordinates=FakeCoordinates(),
        torsion_angles=None,
    )
    assert _error_code(worker.proposal_document, proposal) == ("WORKER_REQUEST_INVALID")


def test_build_worker_payload_binds_identity_and_target_fields() -> None:
    class Doc:
        def __init__(self, mapping: dict[str, object]) -> None:
            self._mapping = mapping

        def to_dict(self) -> dict[str, object]:
            return dict(self._mapping)

    class Coords:
        dtype = "torch.float64"

        def tolist(self) -> list[list[float]]:
            return [[1.0, 2.0, 3.0]]

        def __len__(self) -> int:
            return 1

    class Vec:
        def __init__(self, values: list[float]) -> None:
            self._values = values

        def tolist(self) -> list[float]:
            return list(self._values)

    proposal = SimpleNamespace(
        candidate_id="1gpk_159",
        coordinates=Coords(),
        torsion_angles=Vec([0.1]),
        rotation=Vec([1.0, 0.0, 0.0, 0.0]),
        translation=Vec([0.0, 0.0, 0.0]),
        proposal_index=0,
        seed=7,
        fingerprint_sha256=SHA[1],
        problem_fingerprint_sha256=SHA[2],
        search_space_fingerprint_sha256=SHA[3],
        coordinate_fingerprint_sha256=SHA[4],
    )
    external_proposal = SimpleNamespace(
        candidate_id="1gpk_159",
        target_id="1gpk",
        source_kind="EXTERNAL_POSE",
        context_fingerprint_sha256=SHA[5],
        proposal=proposal,
        canonical_coordinates=((1.0, 2.0, 3.0),),
        atom_mapping=(0, 1, 2),
        mapping_sha256=SHA[6],
        coordinate_evidence_sha256=SHA[7],
        topology_structure_sha256=SHA[8],
        reference_fingerprint_sha256=SHA[9],
        source_receipt_sha256=SHA[10],
        candidate_identity_sha256=SHA[11],
        transform_kind="RIGID",
        contract="r7-sf1-external-proposal/1.0.0",
        proposal_fingerprint_sha256=SHA[12],
    )
    context = SimpleNamespace(
        target_id="1gpk",
        fingerprint_sha256=SHA[13],
        to_dict=lambda: {"fingerprint_sha256": SHA[13], "target_id": "1gpk"},
    )
    pin = SimpleNamespace(
        scorer_context_fingerprint_sha256=SHA[14],
        to_dict=lambda: {"scorer_context_fingerprint_sha256": SHA[14]},
    )
    config = SimpleNamespace(
        fingerprint_sha256=SHA[15],
        to_dict=lambda: {"fingerprint_sha256": SHA[15]},
    )
    options = SimpleNamespace(to_dict=lambda: {"max_pairs": 10})
    receipt = SimpleNamespace(receipt_sha256=SHA[0], to_dict=lambda: {"x": 1})
    target = {
        "receptor_system": {"atoms": 1},
        "ligand_system": {"atoms": 2},
        "pocket": Doc({"pocket_id": "P"}),
    }
    payload = worker.build_worker_payload(
        external_proposal=external_proposal,
        context=context,
        scorer_pin=pin,
        scorer_config=config,
        scorer_backend="RUST_CPU_REQUIRED",
        backend_options=options,
        backend_receipt=receipt,
        target=target,
        authority_input_receipt_sha256=SHA[1],
    )
    assert payload["contract"] == worker.WORKER_REQUEST_CONTRACT
    assert payload["target_id"] == "1gpk"
    assert payload["context_fingerprint_sha256"] == SHA[13]
    assert payload["scorer_context_fingerprint_sha256"] == SHA[14]
    assert payload["config_fingerprint_sha256"] == SHA[15]
    assert payload["proposal_fingerprint_sha256"] == SHA[12]
    assert payload["backend_receipt_sha256"] == SHA[0]
    assert payload["authority_input_receipt_sha256"] == SHA[1]
    assert payload["target"]["receptor_model_index"] == 0
    assert payload["target"]["ligand_model_index"] == 0
    assert payload["target"]["receptor_margin_angstrom"] == 8.0
    assert payload["target"]["pocket"] == {"pocket_id": "P"}
    assert payload["external_proposal"]["proposal"]["coordinates"] == [[1.0, 2.0, 3.0]]
    assert payload["external_proposal"]["canonical_coordinates"] == [[1.0, 2.0, 3.0]]
    assert payload["external_proposal"]["atom_mapping"] == [0, 1, 2]
    # Payload is strict JSON.
    import json

    encoded = json.dumps(payload, sort_keys=True, allow_nan=False)
    assert json.loads(encoded) == payload


# ---------------------------------------------------------------------------
# Adapter production-path worker allowlist and worker-response validation
# ---------------------------------------------------------------------------


def _adapter():
    from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter

    return adapter


def _blocked_code(callable_obj, *args, **kwargs) -> str:
    adapter = _adapter()
    with pytest.raises(adapter.RealScorerCallBlockedError) as info:
        callable_obj(*args, **kwargs)
    return info.value.code


def _error_code_worker(callable_obj, *args, **kwargs) -> str:
    with pytest.raises(worker.NativeScorerWorkerError) as info:
        callable_obj(*args, **kwargs)
    return info.value.code


@pytest.mark.parametrize(
    ("module_name", "attr_name", "expected"),
    (
        (
            "betelgeuze_engine_v2.docking.external_real_scorer_adapter",
            "_test_double_worker",
            "SCORER_WORKER_NOT_APPROVED",
        ),
        (
            "betelgeuze_engine_v2.docking.external_real_scorer_worker",
            "score_pose_mock",
            "SCORER_WORKER_NOT_APPROVED",
        ),
        (
            "betelgeuze_engine_v2.docking.fake_scorer_worker",
            "score_pose",
            "SCORER_WORKER_NOT_APPROVED",
        ),
        (
            "betelgeuze_engine_v2.docking.external_real_scorer_worker",
            "score_pose",
            None,
        ),
        ("", "score_pose", "SCORER_LOADER_BLOCKED"),
        (None, "score_pose", "SCORER_LOADER_BLOCKED"),
        (
            "betelgeuze_engine_v2.docking.external_real_scorer_worker",
            "",
            "SCORER_LOADER_BLOCKED",
        ),
    ),
)
def test_production_worker_allowlist_and_forbidden_names(
    module_name: object, attr_name: object, expected: str | None
) -> None:
    adapter = _adapter()
    if expected is None:
        assert adapter.verify_approved_worker_identity(module_name, attr_name) == (
            module_name,
            attr_name,
        )
    else:
        assert (
            _blocked_code(
                adapter.verify_approved_worker_identity, module_name, attr_name
            )
            == expected
        )


def test_approved_worker_seam_matches_the_worker_module_identity() -> None:
    adapter = _adapter()
    assert adapter.APPROVED_WORKER_SEAMS == frozenset(
        {(worker.WORKER_MODULE, worker.WORKER_ATTR)}
    )
    assert adapter.APPROVED_WORKER_MODULE == worker.WORKER_MODULE
    assert adapter.APPROVED_WORKER_ATTR == worker.WORKER_ATTR
    assert adapter.SF1_MAX_ADDRESS_SPACE_BYTES == 4 * 1024**3
    assert adapter.SF1_MAX_RSS_BYTES == adapter.SF1_MAX_ADDRESS_SPACE_BYTES


def test_session_validation_rejects_test_double_and_mock_sessions() -> None:
    adapter = _adapter()
    base = {
        "worker_module": adapter.APPROVED_WORKER_MODULE,
        "worker_attr": adapter.APPROVED_WORKER_ATTR,
    }
    for overrides, code in (
        (
            {
                "worker_module": (
                    "betelgeuze_engine_v2.docking.external_real_scorer_adapter"
                ),
                "worker_attr": "_test_double_worker",
            },
            "SCORER_WORKER_NOT_APPROVED",
        ),
        (
            {
                "worker_module": adapter.APPROVED_WORKER_MODULE,
                "worker_attr": "score_pose_fake",
            },
            "SCORER_WORKER_NOT_APPROVED",
        ),
        ({"scorer_kind": "test_double"}, "SCORER_WORKER_NOT_APPROVED"),
        ({"native_called": False}, "SCORER_WORKER_NOT_APPROVED"),
    ):
        session = SimpleNamespace(**{**base, **overrides})
        assert (
            _blocked_code(adapter._validate_session, SimpleNamespace(), session) == code
        )


def _validated(overrides: dict[str, object] | None = None) -> dict[str, object]:
    values: dict[str, object] = {
        "worker_module": worker.WORKER_MODULE,
        "worker_attr": worker.WORKER_ATTR,
        "config_fingerprint_sha256": IDENTITIES["config_fingerprint_sha256"],
        "backend_receipt_sha256": IDENTITIES["backend_receipt_sha256"],
        "authority_input_receipt_sha256": IDENTITIES["authority_input_receipt_sha256"],
        "scorer_context_fingerprint_sha256": SHA[7],
    }
    values.update(overrides or {})
    return values


def _common_context() -> SimpleNamespace:
    return SimpleNamespace(scorer_id="chemistry_pose_scorer_v1", scorer_version="1.0.0")


def _strict_response(
    overrides: dict[str, object] | None = None,
    terms: dict[str, object] | None = None,
) -> dict[str, object]:
    adapter = _adapter()
    terms_doc = terms if terms is not None else _terms_document()
    payload: dict[str, object] = {
        "contract": worker.WORKER_RESPONSE_CONTRACT,
        "worker_module": worker.WORKER_MODULE,
        "worker_attr": worker.WORKER_ATTR,
        "scorer_id": "chemistry_pose_scorer_v1",
        "scorer_version": "1.0.0",
        "proposal_fingerprint_sha256": IDENTITIES["proposal_fingerprint_sha256"],
        "context_fingerprint_sha256": IDENTITIES["context_fingerprint_sha256"],
        "config_fingerprint_sha256": IDENTITIES["config_fingerprint_sha256"],
        "backend_receipt_sha256": IDENTITIES["backend_receipt_sha256"],
        "backend_receipt": {"receipt_sha256": IDENTITIES["backend_receipt_sha256"]},
        "authority_input_receipt_sha256": IDENTITIES["authority_input_receipt_sha256"],
        "scorer_context_fingerprint_sha256": SHA[7],
        "score_terms": terms_doc,
        "total_score": terms_doc["total_score"],
    }
    payload.update(overrides or {})
    payload["result_digest_sha256"] = adapter._sha256_json(payload)
    return payload


def _verify_response(payload: Mapping[str, object]) -> Mapping[str, object]:
    adapter = _adapter()
    return adapter._verify_worker_response(
        payload,
        proposal_fingerprint_sha256=IDENTITIES["proposal_fingerprint_sha256"],
        context_fingerprint_sha256=IDENTITIES["context_fingerprint_sha256"],
        validated=_validated(),
        common_context=_common_context(),
    )


def test_strict_worker_response_is_validated_and_returns_terms() -> None:
    payload = _strict_response()
    result = _verify_response(payload)
    assert result["total_score"] == TERM_VALUES["total_score"]
    assert (
        result["proposal_fingerprint_sha256"]
        == IDENTITIES["proposal_fingerprint_sha256"]
    )


@pytest.mark.parametrize(
    "field",
    (
        "proposal_fingerprint_sha256",
        "context_fingerprint_sha256",
        "config_fingerprint_sha256",
        "backend_receipt_sha256",
        "authority_input_receipt_sha256",
        "scorer_context_fingerprint_sha256",
        "worker_module",
        "worker_attr",
    ),
)
def test_strict_worker_response_top_level_identity_tamper_rejected(field: str) -> None:
    overrides: dict[str, object] = {}
    if field in ("worker_module", "worker_attr"):
        overrides[field] = "tampered"
    else:
        overrides[field] = SHA[8]
    payload = _strict_response(overrides)
    assert (
        _blocked_code(_verify_response, payload) == "SCORER_RETURN_CONTRACT_VIOLATION"
    )


def test_strict_worker_response_contract_digest_and_total_tamper_rejected() -> None:
    payload = _strict_response({"contract": "unknown/1.0.0"})
    assert (
        _blocked_code(_verify_response, payload) == "SCORER_RETURN_CONTRACT_VIOLATION"
    )
    payload = _strict_response()
    payload["result_digest_sha256"] = SHA[9]
    assert (
        _blocked_code(_verify_response, payload) == "SCORER_RETURN_CONTRACT_VIOLATION"
    )
    payload = _strict_response()
    payload["total_score"] = float(payload["total_score"]) + 1.0
    adapter = _adapter()
    payload["result_digest_sha256"] = adapter._sha256_json(
        {key: value for key, value in payload.items() if key != "result_digest_sha256"}
    )
    assert (
        _blocked_code(_verify_response, payload) == "SCORER_RETURN_CONTRACT_VIOLATION"
    )


def test_strict_worker_response_terms_fingerprint_and_receipt_tamper_rejected() -> None:
    terms = _terms_document(proposal_fingerprint_sha256=SHA[8])
    payload = _strict_response(terms=terms)
    assert (
        _blocked_code(_verify_response, payload) == "SCORER_RETURN_CONTRACT_VIOLATION"
    )

    payload = _strict_response()
    payload["score_terms"] = _terms_document()
    payload["score_terms"]["receipt_sha256"] = SHA[10]  # type: ignore[index]
    adapter = _adapter()
    payload["result_digest_sha256"] = adapter._sha256_json(
        {key: value for key, value in payload.items() if key != "result_digest_sha256"}
    )
    assert (
        _blocked_code(_verify_response, payload) == "SCORER_RETURN_CONTRACT_VIOLATION"
    )

    payload = _strict_response({"backend_receipt": {"receipt_sha256": SHA[11]}})
    assert (
        _blocked_code(_verify_response, payload) == "SCORER_RETURN_CONTRACT_VIOLATION"
    )

    payload = _strict_response()
    del payload["score_terms"]
    del payload["total_score"]
    adapter = _adapter()
    payload["result_digest_sha256"] = adapter._sha256_json(
        {key: value for key, value in payload.items() if key != "result_digest_sha256"}
    )
    assert (
        _blocked_code(_verify_response, payload) == "SCORER_RETURN_CONTRACT_VIOLATION"
    )


def test_receipt_projection_digest_binding() -> None:
    adapter = _adapter()
    projection = {
        "schema_id": "synthetic-receipt/1.0.0",
        "backend": "RUST_CPU_REQUIRED",
    }
    digest = adapter._sha256_json(projection)
    receipt = {**projection, "receipt_sha256": digest}
    adapter._verify_receipt_projection(receipt, expected_sha256=digest)
    tampered = {**receipt, "backend": "OTHER"}
    assert (
        _blocked_code(
            adapter._verify_receipt_projection, tampered, expected_sha256=digest
        )
        == "SCORER_RETURN_CONTRACT_VIOLATION"
    )


def test_ligand_context_identity_uses_product_topology_digest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from betelgeuze_engine_v2.molecular import serialization

    context = SimpleNamespace(
        ligand_topology=SimpleNamespace(system_sha256=SHA[3]),
        ligand_system_sha256="must-not-be-read",
    )
    monkeypatch.setattr(
        serialization,
        "canonical_system_sha256",
        lambda ligand: SHA[3],
    )
    worker._validate_context_ligand_identity(object(), context)
    context.ligand_topology.system_sha256 = SHA[4]
    with pytest.raises(worker.NativeScorerWorkerError) as info:
        worker._validate_context_ligand_identity(object(), context)
    assert info.value.code == "WORKER_CONTEXT_MISMATCH"
