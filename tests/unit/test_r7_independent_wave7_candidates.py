"""Independent Wave 7 QA: 1gpk preparation runner, candidates, claims."""

from __future__ import annotations

import ast
import dataclasses
import json
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import pytest

rdkit = pytest.importorskip("rdkit")

from rdkit import Chem  # noqa: E402
from rdkit.Chem import AllChem  # noqa: E402

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep  # noqa: E402
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner  # noqa: E402

CATION_SMILES = "CC1=CC=CCC1C(=O)NCC2=CC=C(C)[NH+]=C2"
CANDIDATES = tuple(prep.APPROVED_CANDIDATE_IDS)
DEFAULT_POLICY = prep.DEFAULT_PREPARATION_POLICY
REBUILD_POLICY = prep.REBUILD_H_FROM_HEAVY


@lru_cache(maxsize=None)
def _embedded(smiles: str, seed: int) -> Chem.Mol:
    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    params = AllChem.ETKDGv3()
    params.randomSeed = seed
    assert AllChem.EmbedMolecule(mol, params) == 0
    Chem.SanitizeMol(mol)
    return Chem.Mol(mol)


@lru_cache(maxsize=None)
def _embedded_heavy(smiles: str, seed: int) -> Chem.Mol:
    mol = Chem.MolFromSmiles(smiles)
    params = AllChem.ETKDGv3()
    params.randomSeed = seed
    assert AllChem.EmbedMolecule(mol, params) == 0
    Chem.SanitizeMol(mol)
    return Chem.Mol(mol)


def _ligand(seed: int = 0xF00D) -> Chem.Mol:
    return Chem.Mol(_embedded(CATION_SMILES, seed))


def _heavy_only_ligand() -> Chem.Mol:
    return Chem.Mol(_embedded_heavy(CATION_SMILES, 0xF00D))


def _heavy_reference() -> Chem.Mol:
    return Chem.Mol(_embedded_heavy(CATION_SMILES, 0xF00D))


def _pocket(seed: int = 0xBEEF) -> Chem.Mol:
    return Chem.Mol(_embedded("CC(=O)C", seed))


def _receptor(seed: int = 0xCAFE) -> Chem.Mol:
    return Chem.Mol(_embedded("CC", seed))


def _error_code(func, *args, **kwargs) -> str:
    with pytest.raises(prep.PreparationError) as exc:
        func(*args, **kwargs)
    return exc.value.code


def _heavy_order(molecule: Chem.Mol) -> tuple[str, ...]:
    return tuple(
        atom.GetSymbol() for atom in molecule.GetAtoms() if atom.GetAtomicNum() > 1
    )


@lru_cache(maxsize=None)
def _source_pins() -> dict[str, str]:
    return runner.compute_source_binding_sha256()


def _approval(**overrides):
    now = datetime.now(timezone.utc)
    base = runner.SF1AApprovalArtifact(
        approval_id="synthetic-wave7-approval",
        status="APPROVED",
        approval_nonce="synthetic-wave7-nonce",
        approval_message_id="synthetic-wave7-message",
        claim_path="/tmp/synthetic-wave7-claim.json",
        issued_at=(now - timedelta(minutes=1)).isoformat(),
        expires_at=(now + timedelta(hours=1)).isoformat(),
        wall_time_limit_seconds=runner.WALL_TIME_LIMIT_SECONDS,
        address_space_limit_bytes=runner.ADDRESS_SPACE_LIMIT_BYTES,
        **_source_pins(),
    )
    if overrides:
        return dataclasses.replace(base, **overrides)
    return base


def _frozen(
    *,
    receptor_molecule: Chem.Mol | None = None,
    reference_molecule: Chem.Mol | None = None,
    pocket_atom_indices: tuple[int, ...] = (0, 1),
    **overrides,
) -> runner.FrozenComplexInput:
    values = {
        "complex_file_sha256": prep.FRAME_COMPLEX_SHA256,
        "frame_freeze_sha256": prep.FRAME_FREEZE_SHA256,
        "reference_mapping_sha256": prep.REFERENCE_MAPPING_SHA256,
        "receptor_molecule": receptor_molecule
        if receptor_molecule is not None
        else _receptor(),
        "pocket_atom_indices": tuple(pocket_atom_indices),
        "reference_molecule": reference_molecule
        if reference_molecule is not None
        else _heavy_reference(),
    }
    values.update(overrides)
    return runner.FrozenComplexInput(**values)


class _Loader:
    """Synthetic CASF two-Mol tuple loader (never touches real CASF files)."""

    def __init__(
        self,
        *,
        fail: tuple[str, ...] = (),
        mutations: dict[str, str] | None = None,
        heavy_only: bool = False,
    ) -> None:
        self.calls: list[tuple[str, str]] = []
        self.fail = set(fail)
        self.mutations = dict(mutations or {})
        self.heavy_only = heavy_only

    def load(self, *, candidate_id: str, expected_sha256: str):
        self.calls.append((candidate_id, expected_sha256))
        if candidate_id in self.fail:
            raise RuntimeError(f"synthetic loader failure for {candidate_id}")
        ligand = (
            _heavy_only_ligand()
            if self.heavy_only or self.mutations.get(candidate_id) == "heavy_only"
            else _ligand()
        )
        pocket = _pocket()
        mutation = self.mutations.get(candidate_id)
        if mutation == "row":
            return {"candidate_id": candidate_id, "ligand": ligand, "pocket": pocket}
        if mutation == "file_sha":
            return runner.CASFTwoMolTuple(
                candidate_id=candidate_id,
                file_sha256="a" * 64,
                ligand_molecule=ligand,
                pocket_molecule=pocket,
            )
        if mutation == "tuple_candidate":
            other = CANDIDATES[(CANDIDATES.index(candidate_id) + 1) % len(CANDIDATES)]
            return runner.CASFTwoMolTuple(
                candidate_id=other,
                file_sha256=expected_sha256,
                ligand_molecule=ligand,
                pocket_molecule=pocket,
            )
        if mutation == "same_pocket":
            return runner.CASFTwoMolTuple(
                candidate_id=candidate_id,
                file_sha256=expected_sha256,
                ligand_molecule=ligand,
                pocket_molecule=ligand,
            )
        if mutation == "none_ligand":
            return runner.CASFTwoMolTuple(
                candidate_id=candidate_id,
                file_sha256=expected_sha256,
                ligand_molecule=None,
                pocket_molecule=pocket,
            )
        return runner.CASFTwoMolTuple(
            candidate_id=candidate_id,
            file_sha256=expected_sha256,
            ligand_molecule=ligand,
            pocket_molecule=pocket,
        )


class _Provider:
    def __init__(self, frozen: runner.FrozenComplexInput | None = None, *, error=None):
        self.calls = 0
        self.frozen = frozen
        self.error = error

    def load(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.frozen is not None:
            return self.frozen
        return _frozen()


class _Harness:
    def __init__(
        self,
        tmp_path: Path,
        *,
        approval=None,
        candidate_set=None,
        loader=None,
        provider=None,
        policy: str = DEFAULT_POLICY,
        output_name: str = "out",
        claim_name: str = "claim.json",
    ) -> None:
        self.claim_path = tmp_path / claim_name
        self.output_dir = tmp_path / output_name
        self.approval = dataclasses.replace(
            approval or _approval(), claim_path=str(self.claim_path)
        )
        self.candidate_set = candidate_set or prep.default_approved_candidate_set()
        self.loader = loader or _Loader()
        self.provider = provider or _Provider()
        self.policy = policy
        self.binding = runner.SF1ABindingInputs(
            candidate_set=self.candidate_set,
            casf_loader=self.loader,
            complex_provider=self.provider,
        )
        self.runner = runner.SF1APreparationRunner(
            self.approval,
            binding_inputs=self.binding,
            claim_path=self.claim_path,
            output_dir=self.output_dir,
            policy=self.policy,
        )


def _prepare_record(
    candidate_id: str,
    *,
    mapping_sha: str | None = None,
    casf_sha: str | None = None,
    policy: str = DEFAULT_POLICY,
):
    molecule = _ligand()
    expectations = prep.expected_1gpk_candidate_expectations(candidate_id)
    record = prep.CASFCandidateRecord(
        candidate_id=candidate_id,
        target_id=prep.TARGET_ID,
        molecule=molecule,
        rev7_mapping_sha256=mapping_sha
        if mapping_sha is not None
        else prep.APPROVED_REV7_MAPPING_SHAS[candidate_id],
        expected_heavy_atom_count=expectations["expected_heavy_atom_count"],
        expected_heavy_atom_order=_heavy_order(molecule),
        expected_element_counts=expectations["expected_element_counts"],
        expected_net_charge=expectations["expected_net_charge"],
        casf_file_sha256=casf_sha
        if casf_sha is not None
        else prep.FROZEN_CASF_FILE_SHA256[candidate_id],
        expected_hydrogen_atom_count=expectations["expected_hydrogen_atom_count"],
        expected_total_atom_count=expectations["expected_total_atom_count"],
        rev7_proposal_sha256=None,
    )
    return prep.prepare_ligand(record, policy=policy)


def _common_target():
    receptor = prep.prepare_common_receptor(
        prep.ReceptorInput(
            target_id=prep.TARGET_ID,
            molecule=_receptor(),
            pocket_atom_indices=(0, 1),
        )
    )
    return prep.build_common_target(receptor, prep.default_1gpk_reference())


# ---------------------------------------------------------------------------
# Approval, frozen bindings and candidate set
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"candidate_ids": tuple(reversed(CANDIDATES))}, prep.CANDIDATE_ORDER_MISMATCH),
        ({"candidate_ids": CANDIDATES[:3]}, prep.CANDIDATE_ORDER_MISMATCH),
        (
            {"candidate_ids": CANDIDATES + ("1gpk_999",)},
            prep.CANDIDATE_ORDER_MISMATCH,
        ),
        ({"rev7_rows_sha256": "f" * 64}, prep.REV7_ROWS_SHA_MISMATCH),
        ({"frame_complex_sha256": "f" * 64}, runner.FRAME_COMPLEX_SHA_MISMATCH),
        ({"frame_freeze_sha256": "f" * 64}, runner.FRAME_FREEZE_SHA_MISMATCH),
        ({"reference_mapping_sha256": "f" * 64}, runner.REFERENCE_MAPPING_SHA_MISMATCH),
        ({"evaluator_global_calls_before": 103}, runner.EVALUATOR_BUDGET_MISMATCH),
        ({"evaluator_calls_allowed": 1}, runner.EVALUATOR_BUDGET_MISMATCH),
        ({"status": "PENDING"}, runner.APPROVAL_NOT_APPROVED),
    ],
)
def test_verify_frozen_bindings_rejects_approval_tamper(overrides, code):
    approval = _approval(**overrides)
    assert _error_code(runner.verify_frozen_bindings, approval) == code


def test_verify_frozen_bindings_rejects_per_candidate_casf_and_mapping_tamper():
    base = _approval()
    casf = dict(base.casf_file_sha256_by_candidate)
    casf[CANDIDATES[1]] = "f" * 64
    mapping = dict(base.rev7_mapping_sha256_by_candidate)
    mapping[CANDIDATES[2]] = "f" * 64
    assert (
        _error_code(
            runner.verify_frozen_bindings,
            _approval(casf_file_sha256_by_candidate=casf),
        )
        == prep.CASF_FILE_SHA_MISMATCH
    )
    assert (
        _error_code(
            runner.verify_frozen_bindings,
            _approval(rev7_mapping_sha256_by_candidate=mapping),
        )
        == prep.REV7_MAPPING_SHA_MISMATCH
    )


def test_verify_frozen_bindings_rejects_missing_or_invalid_approval():
    assert _error_code(runner.verify_frozen_bindings, None) == runner.APPROVAL_MISSING
    assert (
        _error_code(runner.verify_frozen_bindings, object()) == runner.APPROVAL_MISSING
    )


def test_frozen_constants_match_reviewed_anchors():
    assert prep.REV7_ROWS_SHA256 == (
        "0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a"
    )
    expected_casf = {
        "1gpk_159": "4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad",
        "1gpk_182": "c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038",
        "1gpk_194": "7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72",
        "1gpk_231": "747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe",
        "1gpk_ligand": "48613c7f493e0a8d575d7545009b7fdae577ee568aece4aee9f1a277b111f72d",
    }
    assert prep.FROZEN_CASF_FILE_SHA256 == expected_casf
    assert CANDIDATES == ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
    assert prep.EVALUATOR_GLOBAL_CALLS_AT_AUTHORING == 104
    assert runner.EVALUATOR_CALLS_AT_WAVE7_AUTHORING == 104
    assert runner.RUNNER_SCORER_STATUS == "BLOCKED"


def test_candidate_set_blocks_reorder_replacement_and_pin_tamper():
    candidate_set = prep.default_approved_candidate_set()
    assert candidate_set.candidate_ids == CANDIDATES

    reversed_pins = tuple(reversed(candidate_set.pins))
    assert (
        _error_code(dataclasses.replace, candidate_set, pins=reversed_pins)
        == prep.CANDIDATE_ORDER_MISMATCH
    )

    pins = candidate_set.pins
    replaced = dataclasses.replace(pins[0], candidate_id="1gpk_999")
    assert (
        _error_code(dataclasses.replace, candidate_set, pins=(replaced,) + pins[1:])
        == prep.CANDIDATE_ORDER_MISMATCH
    )

    tampered_mapping = dataclasses.replace(pins[0], rev7_mapping_sha256="f" * 64)
    assert (
        _error_code(
            dataclasses.replace,
            candidate_set,
            pins=(tampered_mapping,) + pins[1:],
        )
        == prep.REV7_MAPPING_SHA_MISMATCH
    )
    tampered_casf = dataclasses.replace(pins[0], casf_file_sha256="f" * 64)
    assert (
        _error_code(
            dataclasses.replace,
            candidate_set,
            pins=(tampered_casf,) + pins[1:],
        )
        == prep.CASF_FILE_SHA_MISMATCH
    )
    tampered_heavy = dataclasses.replace(pins[0], heavy_atom_count=17)
    assert (
        _error_code(
            dataclasses.replace,
            candidate_set,
            pins=(tampered_heavy,) + pins[1:],
        )
        == prep.ATOM_COUNT_MISMATCH
    )


def test_approved_candidate_set_with_proposals_never_backfills():
    missing_proposals = {CANDIDATES[0]: "a" * 64}
    code = _error_code(prep.approved_candidate_set_with_proposals, missing_proposals)
    assert code == prep.REV7_PROPOSAL_SHA_MISSING
    full = prep.approved_candidate_set_with_proposals(
        {
            candidate_id: "%064x" % (index + 100)
            for index, candidate_id in enumerate(CANDIDATES)
        }
    )
    assert [pin.rev7_proposal_sha256 for pin in full.pins] == [
        "%064x" % (index + 100) for index in range(4)
    ]


# ---------------------------------------------------------------------------
# Binding and binding integrity
# ---------------------------------------------------------------------------


def test_bind_candidates_blocks_order_duplicates_missing_and_replacement():
    target = _common_target()
    prepared = [_prepare_record(candidate_id) for candidate_id in CANDIDATES]
    candidate_set = prep.default_approved_candidate_set()
    bound = prep.bind_candidates(
        tuple(prepared), common_target=target, candidate_set=candidate_set
    )
    assert [binding.candidate_id for binding in bound.bindings] == list(CANDIDATES)
    assert all(binding.rev7_proposal_sha256 is None for binding in bound.bindings)
    assert bound.candidate_set.binding_sha256 == candidate_set.binding_sha256
    assert (
        bound.digest_sha256
        == prep.bind_candidates(
            tuple(prepared), common_target=target, candidate_set=candidate_set
        ).digest_sha256
    )

    cases = [
        (
            (prepared[0], prepared[1], prepared[3], prepared[2]),
            prep.CANDIDATE_ORDER_MISMATCH,
        ),
        (
            (prepared[0], prepared[0], prepared[1], prepared[2], prepared[3]),
            prep.DUPLICATE_CANDIDATE,
        ),
        (tuple(prepared[:3]), prep.CANDIDATE_MISSING),
        ((), prep.CANDIDATE_MISSING),
    ]
    for candidates, code in cases:
        assert (
            _error_code(
                prep.bind_candidates,
                candidates,
                common_target=target,
                candidate_set=candidate_set,
            )
            == code
        )

    assert (
        _error_code(
            prep.bind_candidates,
            ("not-a-record",),
            common_target=target,
            candidate_set=candidate_set,
        )
        == prep.CANDIDATE_INVALID
    )

    assert (
        _error_code(
            _prepare_record,
            CANDIDATES[0],
            mapping_sha=prep.APPROVED_REV7_MAPPING_SHAS[CANDIDATES[1]],
        )
        == prep.REV7_MAPPING_SHA_MISMATCH
    )
    assert (
        _error_code(_prepare_record, CANDIDATES[0], casf_sha="f" * 64)
        == prep.CASF_FILE_SHA_MISMATCH
    )

    assert (
        _error_code(
            prep.bind_candidates,
            tuple(prepared),
            common_target=target,
            candidate_set=candidate_set,
            proposal_sha256_by_candidate={CANDIDATES[0]: "f" * 64},
        )
        == prep.REV7_PROPOSAL_SHA_MISMATCH
    )


def test_bind_candidates_blocks_unapproved_extra_candidate():
    target = _common_target()
    prepared = [_prepare_record(candidate_id) for candidate_id in CANDIDATES]
    expectations = prep.expected_1gpk_candidate_expectations(CANDIDATES[0])
    molecule = _ligand()
    rogue_record = prep.CASFCandidateRecord(
        candidate_id="1gpk_999",
        target_id=prep.TARGET_ID,
        molecule=molecule,
        rev7_mapping_sha256=prep.APPROVED_REV7_MAPPING_SHAS[CANDIDATES[0]],
        expected_heavy_atom_count=expectations["expected_heavy_atom_count"],
        expected_heavy_atom_order=_heavy_order(molecule),
        expected_element_counts=expectations["expected_element_counts"],
        expected_net_charge=expectations["expected_net_charge"],
        casf_file_sha256=prep.FROZEN_CASF_FILE_SHA256[CANDIDATES[0]],
        expected_hydrogen_atom_count=expectations["expected_hydrogen_atom_count"],
        expected_total_atom_count=expectations["expected_total_atom_count"],
        rev7_proposal_sha256=None,
    )
    rogue = prep.prepare_ligand(rogue_record, policy=DEFAULT_POLICY)
    code = _error_code(
        prep.bind_candidates,
        tuple(prepared) + (rogue,),
        common_target=target,
        candidate_set=prep.default_approved_candidate_set(),
    )
    assert code == prep.CANDIDATE_NOT_APPROVED


# ---------------------------------------------------------------------------
# Runner end-to-end with synthetic fixtures
# ---------------------------------------------------------------------------


def test_preflight_ready_without_loading_or_claiming(tmp_path):
    loader = _Loader(fail=CANDIDATES)
    provider = _Provider(error=RuntimeError("provider must not be called"))
    harness = _Harness(tmp_path, loader=loader, provider=provider)
    gate = harness.runner.preflight()
    assert gate.ready is True
    assert gate.refusals == ()
    assert loader.calls == []
    assert provider.calls == 0
    assert not harness.claim_path.exists()
    assert not harness.output_dir.exists()
    assert runner.preflight_runner(
        harness.approval,
        binding_inputs=harness.binding,
        claim_path=harness.claim_path,
        output_dir=harness.output_dir,
    ).ready


def test_preflight_refuses_non_empty_output_and_policy_mismatch(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "stale.txt").write_text("x")
    harness = _Harness(tmp_path)
    gate = harness.runner.preflight()
    assert gate.ready is False
    assert any(
        refusal.startswith(runner.OUTPUT_DIR_NOT_EMPTY) for refusal in gate.refusals
    )
    assert harness.loader.calls == []

    rebuild_approval = _approval(preparation_policy=REBUILD_POLICY)
    mismatch = _Harness(
        tmp_path,
        approval=rebuild_approval,
        claim_name="claim2.json",
        output_name="out2",
    )
    gate = mismatch.runner.preflight()
    assert gate.ready is False
    assert any(
        refusal.startswith(runner.PREPARATION_POLICY_MISMATCH)
        for refusal in gate.refusals
    )
    rebuild_runner = _Harness(
        tmp_path,
        policy=REBUILD_POLICY,
        claim_name="claim3.json",
        output_name="out3",
    )
    gate = rebuild_runner.runner.preflight()
    assert gate.ready is False
    assert any(
        refusal.startswith(runner.PREPARATION_POLICY_MISMATCH)
        for refusal in gate.refusals
    )


def test_synthetic_run_preserves_four_candidates_explicit_h_and_blocks_scorer(
    tmp_path,
):
    harness = _Harness(tmp_path)
    result = harness.runner.run()
    assert result.contract == runner.RUNNER_CONTRACT
    assert result.status == "COMPLETED"
    assert (result.attempted_count, result.completed_count, result.failed_count) == (
        4,
        4,
        0,
    )
    assert result.preparation_policy == prep.PRESERVE_EXPLICIT_H
    assert [record.candidate_id for record in result.candidates] == list(CANDIDATES)
    assert result.scorer_called is False
    assert result.scorer_status == "BLOCKED"
    assert (result.evaluator_calls_before, result.evaluator_calls_after) == (104, 104)
    assert isinstance(result.preparation_binding_sha256, str)
    assert len(result.preparation_binding_sha256) == 64
    assert result.not_run_count == 0
    assert result.claim_receipt.approval_id == harness.approval.approval_id
    assert result.claim_receipt.claim_path == str(harness.claim_path)
    assert [call[0] for call in harness.loader.calls] == list(CANDIDATES)
    assert [call[1] for call in harness.loader.calls] == [
        prep.FROZEN_CASF_FILE_SHA256[candidate_id] for candidate_id in CANDIDATES
    ]
    assert harness.provider.calls == 1

    for record in result.candidates:
        assert record.status == "COMPLETED"
        assert record.reload_verified is True
        assert record.failure is None
        assert len(record.raw_coordinates) == 37
        assert len(record.prepared_coordinates) == 37
        assert record.raw_coordinates == record.prepared_coordinates
        assert record.raw_atom_order == record.prepared_atom_order
        assert record.raw_atom_order.count("H") == 19
        assert record.raw_atom_order.count("C") == 15
        assert record.raw_atom_order.count("N") == 2
        assert record.raw_atom_order.count("O") == 1
        assert len(record.hydrogen_parent_map) == 19
        for hydrogen_index, parent_index in record.hydrogen_parent_map:
            assert record.raw_atom_order[hydrogen_index] == "H"
            assert record.raw_atom_order[parent_index] != "H"
            assert hydrogen_index != parent_index
        assert len(set(index for index, _ in record.hydrogen_parent_map)) == 19
        assert record.prepared_ligand_sha256
        assert record.pocket_diagnostics is not None
        assert record.pocket_diagnostics["role"] == "pocket_diagnostics_only"
        assert record.pocket_diagnostics["atom_count"] == 10
        assert record.pocket_diagnostics["raw_coordinates"] != record.raw_coordinates

    assert harness.claim_path.exists()
    assert (harness.claim_path.stat().st_mode & 0o777) == 0o600
    claim = json.loads(harness.claim_path.read_text())
    assert claim["consumed"] is True
    assert claim["approval_id"] == harness.approval.approval_id
    ledger = json.loads((harness.output_dir / "failure_ledger.json").read_text())
    assert (
        ledger["attempted_count"],
        ledger["completed_count"],
        ledger["failed_count"],
    ) == (4, 4, 0)
    assert ledger["failures"] == []
    assert ledger["no_automatic_regeneration"] is True
    result_payload = json.loads((harness.output_dir / "result.json").read_text())
    assert result_payload["result"]["status"] == "COMPLETED"
    assert result_payload["scorer_status"] == "BLOCKED"
    assert result_payload["result"]["scorer_called"] is False
    for candidate_id in CANDIDATES:
        assert (
            harness.output_dir / "candidate_arrays" / f"{candidate_id}.json"
        ).is_file()
    assert (harness.output_dir / "receptor_reference.json").is_file()


@pytest.mark.parametrize(
    ("mutation", "code", "aborts"),
    [
        ("tuple_candidate", runner.CASF_TUPLE_INVALID, True),
        ("row", runner.CASF_TUPLE_INVALID, True),
        ("file_sha", prep.CASF_FILE_SHA_MISMATCH, True),
        ("none_ligand", runner.LIGAND_ROLE_INVALID, False),
        ("same_pocket", runner.POCKET_ROLE_INVALID, False),
        ("heavy_only", runner.LIGAND_ROLE_INVALID, False),
    ],
)
def test_runner_rejects_candidate_replacement_and_mol_role_mismatch(
    tmp_path, mutation, code, aborts
):
    loader = _Loader(mutations={CANDIDATES[1]: mutation})
    harness = _Harness(tmp_path, loader=loader)
    result = harness.runner.run()
    if aborts:
        assert result.status == "ABORTED"
        assert result.abort_code == code
        assert (
            result.attempted_count,
            result.completed_count,
            result.failed_count,
            result.not_run_count,
        ) == (2, 1, 1, 2)
        expected_statuses = ["COMPLETED", "FAILED", "NOT_RUN", "NOT_RUN"]
        expected_ledger = (2, 1, 1)
        expected_calls = [call[0] for call in loader.calls[:2]]
        assert expected_calls == list(CANDIDATES[:2])
    else:
        assert result.status == "PARTIAL"
        assert result.abort_code is None
        assert (
            result.attempted_count,
            result.completed_count,
            result.failed_count,
            result.not_run_count,
        ) == (4, 3, 1, 0)
        expected_statuses = ["COMPLETED", "FAILED", "COMPLETED", "COMPLETED"]
        expected_ledger = (4, 3, 1)
        assert [call[0] for call in loader.calls] == list(CANDIDATES)
    assert result.preparation_binding_sha256 is None
    assert [record.status for record in result.candidates] == expected_statuses
    failure = result.failures[0]
    assert failure.candidate_id == CANDIDATES[1]
    assert failure.error_code == code
    assert failure.stage == "preparation"
    failed_record = result.candidates[1]
    assert failed_record.failure == failure
    assert failed_record.raw_coordinates is None
    assert failed_record.prepared_coordinates is None
    assert failed_record.reload_verified is False
    assert loader.calls[1][1] == prep.FROZEN_CASF_FILE_SHA256[CANDIDATES[1]]
    ledger = json.loads((harness.output_dir / "failure_ledger.json").read_text())
    assert (
        ledger["attempted_count"],
        ledger["completed_count"],
        ledger["failed_count"],
    ) == expected_ledger
    assert ledger["no_automatic_regeneration"] is True
    assert [item["candidate_id"] for item in ledger["failures"]] == [CANDIDATES[1]]
    assert [item["error_code"] for item in ledger["failures"]] == [code]
    assert result.scorer_called is False
    assert result.evaluator_calls_before == result.evaluator_calls_after == 104


def test_runner_runtime_abort_denominators_and_no_bind(tmp_path):
    loader = _Loader(fail=CANDIDATES)
    harness = _Harness(tmp_path, loader=loader)
    result = harness.runner.run()
    assert result.status == "ABORTED"
    assert result.abort_code == runner.REAL_CASF_LOADING_BLOCKED
    assert (
        result.attempted_count,
        result.completed_count,
        result.failed_count,
        result.not_run_count,
    ) == (1, 0, 1, 3)
    assert {failure.error_code for failure in result.failures} == {
        runner.REAL_CASF_LOADING_BLOCKED
    }
    assert [record.status for record in result.candidates] == [
        "FAILED",
        "NOT_RUN",
        "NOT_RUN",
        "NOT_RUN",
    ]
    assert result.preparation_binding_sha256 is None
    assert result.scorer_called is False
    assert result.scorer_status == "BLOCKED"
    ledger = json.loads((harness.output_dir / "failure_ledger.json").read_text())
    assert (
        ledger["attempted_count"],
        ledger["completed_count"],
        ledger["failed_count"],
    ) == (1, 0, 1)
    assert harness.claim_path.exists()


def test_rebuild_h_policy_is_explicit_only_and_handles_heavy_only(tmp_path):
    approval = _approval(preparation_policy=REBUILD_POLICY)
    loader = _Loader(heavy_only=True)
    harness = _Harness(
        tmp_path,
        approval=approval,
        policy=REBUILD_POLICY,
        loader=loader,
        claim_name="claim-rebuild.json",
        output_name="out-rebuild",
    )
    result = harness.runner.run()
    assert result.status == "COMPLETED"
    assert result.preparation_policy == REBUILD_POLICY
    assert (result.completed_count, result.failed_count) == (4, 0)
    for record in result.candidates:
        assert len(record.raw_coordinates) == 18
        assert len(record.prepared_coordinates) == 37
        assert record.raw_atom_order.count("H") == 0
        assert record.prepared_atom_order.count("H") == 19
        assert (
            tuple(symbol for symbol in record.prepared_atom_order if symbol != "H")
            == record.raw_atom_order
        )
        assert len(record.hydrogen_parent_map) == 19
        assert record.prepared_ligand_sha256

    preserve = _Harness(
        tmp_path,
        loader=_Loader(heavy_only=True),
        claim_name="claim-preserve.json",
        output_name="out-preserve",
    )
    preserved = preserve.runner.run()
    assert preserved.status == "FAILED"
    assert (preserved.completed_count, preserved.failed_count) == (0, 4)
    assert {failure.error_code for failure in preserved.failures} == {
        runner.LIGAND_ROLE_INVALID
    }


def test_runner_rejects_explicit_h_or_wrong_reference_and_consumes_claim(tmp_path):
    explicit_h_reference = _frozen(reference_molecule=_ligand())
    harness = _Harness(
        tmp_path,
        provider=_Provider(explicit_h_reference),
        claim_name="claim-ref.json",
        output_name="out-ref",
    )
    with pytest.raises(prep.PreparationError) as exc:
        harness.runner.run()
    assert exc.value.code == prep.ATOM_COUNT_MISMATCH
    assert harness.claim_path.exists()
    assert harness.loader.calls == []

    wrong_reference = _frozen(reference_molecule=_embedded_heavy("c1ccccc1", 0xB0B))
    harness2 = _Harness(
        tmp_path,
        provider=_Provider(wrong_reference),
        claim_name="claim-ref2.json",
        output_name="out-ref2",
    )
    with pytest.raises(prep.PreparationError) as exc2:
        harness2.runner.run()
    assert exc2.value.code == prep.ATOM_COUNT_MISMATCH
    assert harness2.claim_path.exists()


def test_runner_rejects_frozen_complex_sha_mismatch(tmp_path):
    approval = _approval()
    frozen = _frozen(complex_file_sha256="f" * 64)
    harness = _Harness(
        tmp_path,
        approval=approval,
        provider=_Provider(frozen),
        claim_name="claim-sha.json",
        output_name="out-sha",
    )
    with pytest.raises(prep.PreparationError) as exc:
        harness.runner.run()
    assert exc.value.code == runner.FRAME_COMPLEX_SHA_MISMATCH
    assert harness.claim_path.exists()
    assert harness.loader.calls == []


def test_single_use_claim_blocks_second_run(tmp_path):
    harness = _Harness(tmp_path)
    first = harness.runner.run()
    assert first.status == "COMPLETED"
    claim_before = harness.claim_path.read_text()
    second = _Harness(tmp_path, output_name="out2")
    gate = second.runner.preflight()
    assert gate.ready is False
    assert any(
        refusal.startswith(runner.CLAIM_ALREADY_CONSUMED) for refusal in gate.refusals
    )
    assert second.loader.calls == []
    assert second.provider.calls == 0
    assert not second.output_dir.exists()
    with pytest.raises(prep.PreparationError) as exc:
        second.runner.run()
    assert exc.value.code == runner.CLAIM_ALREADY_CONSUMED
    assert second.loader.calls == []
    assert second.provider.calls == 0
    assert harness.claim_path.read_text() == claim_before

    receipt = runner.claim_single_use(tmp_path / "direct-claim.json", "approval-x")
    assert receipt.approval_id == "approval-x"
    assert receipt.claim_path.endswith("direct-claim.json")
    with pytest.raises(prep.PreparationError) as direct:
        runner.claim_single_use(tmp_path / "direct-claim.json", "approval-x")
    assert direct.value.code == runner.CLAIM_ALREADY_CONSUMED


def test_failed_run_still_consumes_single_use_claim(tmp_path):
    harness = _Harness(
        tmp_path,
        provider=_Provider(error=RuntimeError("synthetic provider failure")),
    )
    with pytest.raises(prep.PreparationError) as exc:
        harness.runner.run()
    assert exc.value.code == runner.REAL_CASF_LOADING_BLOCKED
    assert harness.claim_path.exists()
    retry = _Harness(tmp_path, output_name="out2")
    gate = retry.runner.preflight()
    assert gate.ready is False
    assert any(
        refusal.startswith(runner.CLAIM_ALREADY_CONSUMED) for refusal in gate.refusals
    )
    assert retry.loader.calls == []


def test_runner_scorer_call_is_blocked_and_no_scorer_imports():
    with pytest.raises(prep.PreparationError) as exc:
        runner.assert_scorer_blocked()
    assert exc.value.code == runner.SCORER_CALL_BLOCKED
    source_path = Path(runner.__file__)
    source = source_path.read_text()
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden = [
        name
        for name in imported
        if name.startswith("external_real_scorer")
        or "external_real_scorer" in name
        or name.startswith("torch")
        or name.startswith("betelgeuze_engine_v2_native")
    ]
    assert forbidden == []
    assert "external_real_scorer" not in source
    assert "run_supervised_call" not in source
