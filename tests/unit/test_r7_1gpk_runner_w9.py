"""Wave-9 runner/CLI tests: supervised wall cap and split mapping pins.

Synthetic/static only.  No real CASF data, no scorer, no docking/minimization.
"""

from __future__ import annotations

import hashlib
import json
import os
import resource
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_worker as worker
from tools.r7 import run_sf1a_preparation as cli

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI = REPO_ROOT / "tools" / "r7" / "run_sf1a_preparation.py"
SYNTHETIC_SHA = "a" * 64
LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
FROZEN_SELECTION = {
    "candidate_set_sha256": (
        "948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489"
    ),
    "selection_sha256": (
        "cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd"
    ),
    "selection_file_sha256": (
        "5b282ffcd1163cdfd0c93076b8ba1b6b13374f3ab3a1415fecfa99bf3553d996"
    ),
    "rev7_rows_sha256": (
        "0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a"
    ),
}


def _embed_ligand(seed: int = 17) -> Any:
    mol = Chem.AddHs(Chem.MolFromSmiles(LIGAND_SMILES))
    assert AllChem.EmbedMolecule(mol, randomSeed=seed) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _embed_receptor() -> Any:
    mol = Chem.MolFromSmiles("CCO")
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=23) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _pocket() -> Any:
    mol = Chem.MolFromSmiles("CCO")
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=29) >= 0
    return mol


class SyntheticCASFLoader:
    def __init__(self, ligand: Any, *, on_load: Any = None) -> None:
        self.ligand = ligand
        self.on_load = on_load
        self.calls: list[str] = []

    def load(self, *, candidate_id: str, expected_sha256: str) -> Any:
        self.calls.append(candidate_id)
        if expected_sha256 != prep.FROZEN_CASF_FILE_SHA256[candidate_id]:
            raise AssertionError("runner must pass the frozen CASF file SHA")
        if self.on_load is not None:
            self.on_load(candidate_id)
        return runner.CASFTwoMolTuple(
            candidate_id=candidate_id,
            file_sha256=expected_sha256,
            ligand_molecule=Chem.Mol(self.ligand),
            pocket_molecule=_pocket(),
        )


class SyntheticComplexProvider:
    def __init__(self, receptor: Any, reference: Any) -> None:
        self.receptor = receptor
        self.reference = reference
        self.calls = 0

    def load(self) -> Any:
        self.calls += 1
        return runner.FrozenComplexInput(
            complex_file_sha256=prep.FRAME_COMPLEX_SHA256,
            frame_freeze_sha256=prep.FRAME_FREEZE_SHA256,
            reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
            receptor_molecule=Chem.Mol(self.receptor),
            pocket_atom_indices=(0, 1),
            reference_molecule=Chem.Mol(self.reference),
        )


@pytest.fixture(scope="module")
def ligand() -> Any:
    return _embed_ligand()


@pytest.fixture(scope="module")
def receptor() -> Any:
    return _embed_receptor()


@pytest.fixture(scope="module")
def reference(ligand: Any) -> Any:
    ref = Chem.RemoveHs(ligand)
    assert ref.GetNumAtoms() == 18
    return ref


@pytest.fixture()
def source_paths(tmp_path: Path) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for field_name in runner.SOURCE_BINDING_FIELDS:
        path = tmp_path / f"synthetic-{field_name}.txt"
        path.write_text(f"synthetic source for {field_name}\n", encoding="utf-8")
        paths[field_name] = path
    return paths


@pytest.fixture(autouse=True)
def _inject_source_paths(
    monkeypatch: pytest.MonkeyPatch, source_paths: dict[str, Path]
) -> None:
    real_verify = runner.verify_source_bindings

    def fake_verify(
        approval: runner.SF1AApprovalArtifact | None,
        *,
        source_paths: dict[str, Path] | None = None,
    ) -> None:
        real_verify(approval, source_paths=source_paths or paths)

    paths = dict(source_paths)
    monkeypatch.setattr(runner, "verify_source_bindings", fake_verify)
    monkeypatch.setattr(cli.runner_mod, "source_binding_paths", lambda: dict(paths))


def _make_approval(
    tmp_path: Path,
    source_paths: dict[str, Path],
    *,
    claim_name: str = "claim.json",
    **overrides: Any,
) -> runner.SF1AApprovalArtifact:
    kwargs: dict[str, Any] = {
        "approval_id": "sf1a-approval-w9-synthetic",
        "status": "APPROVED",
        "approval_message_id": "msg-w9-synthetic-1",
        "approval_nonce": "nonce-w9-synthetic-single-use-1",
        "claim_path": str(tmp_path / claim_name),
        "issued_at": "2020-01-01T00:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
    }
    for field_name in runner.SOURCE_BINDING_FIELDS:
        kwargs[field_name] = hashlib.sha256(
            source_paths[field_name].read_bytes()
        ).hexdigest()
    kwargs.update(overrides)
    return runner.SF1AApprovalArtifact(**kwargs)


def _write_approval_file(path: Path, approval: runner.SF1AApprovalArtifact) -> str:
    raw = approval.to_json().encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _cli_args(
    tmp_path: Path,
    approval_path: Path,
    approval_sha: str,
    *,
    output_dir: Path | None = None,
    synthetic_qa: bool = False,
    wall_seconds: str | None = None,
) -> Any:
    argv = [
        "--approval",
        str(approval_path),
        "--approval-sha256",
        approval_sha,
        "--claim-path",
        str(tmp_path / "claim.json"),
        "--output-dir",
        str(output_dir or tmp_path / "out"),
        "--candidate-input-dir",
        str(tmp_path / "inputs"),
        "--complex-pdb",
        str(tmp_path / "complex.pdb"),
        "--frame-freeze",
        str(tmp_path / "frame_freeze.json"),
        "--reference-mapping",
        str(tmp_path / "reference_mapping.json"),
    ]
    if synthetic_qa:
        argv.append("--synthetic-qa")
    if wall_seconds is not None:
        argv.extend(["--wall-seconds", wall_seconds])
    return cli.build_parser().parse_args(argv)


def _real_source_pins() -> dict[str, str]:
    files = {
        "loader_source_sha256": "betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py",
        "provider_source_sha256": (
            "betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py"
        ),
        "runner_source_sha256": (
            "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py"
        ),
        "policy_document_sha256": "docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md",
    }
    pins: dict[str, str] = {}
    for field_name, rel in files.items():
        path = REPO_ROOT / rel
        pins[field_name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return pins


def _cli_synthetic_approval(tmp_path: Path) -> tuple[Path, str]:
    """Approval that passes the synthetic-QA gate without reading real inputs."""

    candidate_ids = list(prep.APPROVED_CANDIDATE_IDS)
    payload = {
        "contract": runner.SF1A_APPROVAL_CONTRACT,
        "approval_id": "sf1a-approval-w9-cli-synthetic",
        "status": "APPROVED",
        "target_id": "1gpk",
        "preparation_policy": "r7-sf1a-preserve-explicit-h/1.0.0",
        "candidate_ids": candidate_ids,
        "casf_file_sha256_by_candidate": {
            candidate_id: SYNTHETIC_SHA for candidate_id in candidate_ids
        },
        "rev7_mapping_sha256_by_candidate": {
            candidate_id: SYNTHETIC_SHA for candidate_id in candidate_ids
        },
        **FROZEN_SELECTION,
        "frame_complex_sha256": SYNTHETIC_SHA,
        "frame_freeze_sha256": SYNTHETIC_SHA,
        "reference_mapping_sha256": prep.REFERENCE_MAPPING_SHA256,
        "reference_mapping_artifact_sha256": prep.REFERENCE_MAPPING_ARTIFACT_SHA256,
        "evaluator_global_calls_before": 104,
        "evaluator_calls_allowed": 0,
        "approval_nonce": "nonce-w9-cli-single-use",
        "approval_message_id": "msg-w9-cli-approval",
        "claim_path": str(tmp_path / "claim.json"),
        "issued_at": "2020-01-01T00:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
        **_real_source_pins(),
        "wall_time_limit_seconds": 300,
        "address_space_limit_bytes": 4 * 1024 * 1024 * 1024,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    path = tmp_path / "approval.json"
    path.write_bytes(raw)
    return path, hashlib.sha256(raw).hexdigest()


def _run_cli(*args: str, env: dict[str, str] | None = None) -> Any:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=60,
    )


def test_approval_split_reference_pins_and_alias() -> None:
    base = runner.SF1AApprovalArtifact(approval_id="sf1a-approval-w9-pins").to_dict()
    assert base["reference_mapping_sha256"] == prep.REFERENCE_MAPPING_SHA256
    assert (
        base["reference_mapping_artifact_sha256"]
        == prep.REFERENCE_MAPPING_ARTIFACT_SHA256
    )
    assert base["reference_mapping_sha256"] != base["reference_mapping_artifact_sha256"]

    rebuilt = runner.SF1AApprovalArtifact.from_dict(json.loads(json.dumps(base)))
    assert rebuilt.reference_mapping_artifact_sha256 == (
        prep.REFERENCE_MAPPING_ARTIFACT_SHA256
    )

    legacy = dict(base)
    legacy.pop("reference_mapping_sha256")
    legacy["rev7_reference_mapping_sha256"] = prep.REFERENCE_MAPPING_SHA256
    alias_only = runner.SF1AApprovalArtifact.from_dict(legacy)
    assert alias_only.reference_mapping_sha256 == prep.REFERENCE_MAPPING_SHA256

    conflict = dict(base)
    conflict["rev7_reference_mapping_sha256"] = "b" * 64
    with pytest.raises(prep.PreparationError) as info:
        runner.SF1AApprovalArtifact.from_dict(conflict)
    assert info.value.code == runner.APPROVAL_INVALID

    same_identity = dict(base)
    same_identity["reference_mapping_artifact_sha256"] = prep.REFERENCE_MAPPING_SHA256
    same_identity["status"] = "APPROVED"
    same_identity["approval_nonce"] = "nonce-w9-pins"
    same_identity["approval_message_id"] = "msg-w9-pins"
    same_identity["claim_path"] = "/tmp/w9-claim.json"
    same_identity["issued_at"] = "2020-01-01T00:00:00Z"
    same_identity["expires_at"] = "2099-01-01T00:00:00Z"
    for field_name in runner.SOURCE_BINDING_FIELDS:
        same_identity[field_name] = "a" * 64
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_frozen_bindings(
            runner.SF1AApprovalArtifact.from_dict(same_identity)
        )
    assert info.value.code == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_cli_help_and_wall_seconds_validation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--help"]) == cli.EXIT_OK
    help_text = capsys.readouterr().out
    for flag in (
        "--approval",
        "--approval-sha256",
        "--claim-path",
        "--output-dir",
        "--candidate-input-dir",
        "--complex-pdb",
        "--frame-freeze",
        "--reference-mapping",
        "--json",
        "--synthetic-qa",
        "--wall-seconds",
    ):
        assert flag in help_text
    for bad in ("0", "-1", "300.01", "nan", "inf", "abc"):
        approval_path, sha = _cli_synthetic_approval(tmp_path)
        code = cli.main(
            [
                "--approval",
                str(approval_path),
                "--approval-sha256",
                sha,
                "--claim-path",
                str(tmp_path / "claim.json"),
                "--output-dir",
                str(tmp_path / "out"),
                "--candidate-input-dir",
                str(tmp_path / "inputs"),
                "--complex-pdb",
                str(tmp_path / "complex.pdb"),
                "--frame-freeze",
                str(tmp_path / "ff.json"),
                "--reference-mapping",
                str(tmp_path / "rm.json"),
                "--wall-seconds",
                bad,
            ]
        )
        assert code == cli.EXIT_USAGE
        assert not (tmp_path / "claim.json").exists()
    assert cli.main([]) == cli.EXIT_USAGE


def test_cli_rejects_rule_violating_approval_mapping_pins(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    approval_path, sha = _cli_synthetic_approval(tmp_path)
    payload = json.loads(approval_path.read_text(encoding="utf-8"))
    payload["reference_mapping_sha256"] = "b" * 64
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    approval_path.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    code = cli.main(
        [
            "--approval",
            str(approval_path),
            "--approval-sha256",
            sha,
            "--claim-path",
            str(tmp_path / "claim.json"),
            "--output-dir",
            str(tmp_path / "out"),
            "--candidate-input-dir",
            str(tmp_path / "inputs"),
            "--complex-pdb",
            str(tmp_path / "complex.pdb"),
            "--frame-freeze",
            str(tmp_path / "ff.json"),
            "--reference-mapping",
            str(tmp_path / "rm.json"),
            "--json",
        ]
    )
    assert code == cli.EXIT_APPROVAL_FAILED
    assert not (tmp_path / "claim.json").exists()


def test_cli_forces_address_space_limit_and_passes_split_pins(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    approval_path = tmp_path / "approval.json"
    sha = _write_approval_file(approval_path, approval)
    args = _cli_args(tmp_path, approval_path, sha)
    captured: dict[str, Any] = {}
    provider_kwargs_seen: dict[str, Any] = {}

    def loader_factory(
        candidate_input_dir: str, *, expected_sha256_by_candidate: dict[str, str]
    ) -> SyntheticCASFLoader:
        assert expected_sha256_by_candidate == dict(
            approval.casf_file_sha256_by_candidate
        )
        return SyntheticCASFLoader(ligand)

    def provider_factory(complex_pdb: str, **kwargs: Any) -> SyntheticComplexProvider:
        provider_kwargs_seen.update(kwargs)
        return SyntheticComplexProvider(receptor, reference)

    real_runner = cli.runner_mod.SF1APreparationRunner

    def runner_factory(
        approval_arg: runner.SF1AApprovalArtifact, **kwargs: Any
    ) -> runner.SF1APreparationRunner:
        captured.update(kwargs)
        return real_runner(approval_arg, **kwargs)

    summary = cli.execute_cli(
        args,
        loader_factory=loader_factory,
        provider_factory=provider_factory,
        runner_factory=runner_factory,
    )
    # The in-process QA helper must never lower RLIMIT_AS in the parent
    # process; the real CLI applies it inside the supervised worker child
    # (asserted through progress.json in the timeout test below).
    assert captured["enforce_address_space_limit"] is False
    assert captured["pre_candidate_hook"] is None
    assert (
        provider_kwargs_seen["expected_reference_mapping_sha256"]
        == approval.reference_mapping_sha256
    )
    assert (
        provider_kwargs_seen["expected_reference_mapping_artifact_sha256"]
        == approval.reference_mapping_artifact_sha256
    )
    assert summary["status"] == "COMPLETED"
    assert summary["address_space_limit_enforced"] is False
    assert summary["applied_soft_limit_bytes"] is None
    assert summary["applied_hard_limit_bytes"] is None
    assert summary["address_space_limit_bytes"] == runner.ADDRESS_SPACE_LIMIT_BYTES
    assert summary["observed_memory_kind"] == "peak_rss"
    assert summary["address_space_limit_kind"] == "RLIMIT_AS"
    assert summary["scorer_called"] is False


def test_cli_supervised_timeout_preserves_claim_progress_and_ledger(
    tmp_path: Path,
) -> None:
    approval_path, sha = _cli_synthetic_approval(tmp_path)
    env = os.environ.copy()
    env[worker.SYNTHETIC_DELAY_ENV] = "30"
    common = [
        "--approval",
        str(approval_path),
        "--approval-sha256",
        sha,
        "--claim-path",
        str(tmp_path / "claim.json"),
        "--output-dir",
        str(tmp_path / "out"),
        "--candidate-input-dir",
        str(tmp_path / "inputs"),
        "--complex-pdb",
        str(tmp_path / "complex.pdb"),
        "--frame-freeze",
        str(tmp_path / "ff.json"),
        "--reference-mapping",
        str(tmp_path / "rm.json"),
        "--synthetic-qa",
        "--json",
        "--wall-seconds",
        "0.5",
    ]
    result = _run_cli(*common, env=env)
    assert result.returncode == worker.EXIT_WALL_TIMEOUT
    payload = json.loads(result.stdout)
    assert payload["status"] == "REJECTED"
    assert payload["error_code"] == "WALL_TIME_LIMIT_EXCEEDED"
    assert payload["exit_code"] == worker.EXIT_WALL_TIMEOUT
    out = tmp_path / "out"
    assert (tmp_path / "claim.json").is_file()
    assert not (out / "result.json").exists()
    progress = json.loads((out / "progress.json").read_text(encoding="utf-8"))
    assert progress["phase"] == "claimed"
    assert [row["status"] for row in progress["candidates"]] == ["NOT_RUN"] * 4
    assert progress["not_run_count"] == 4
    metrics = progress["resource_metrics"]
    assert metrics["address_space_limit_enforced"] is True
    assert metrics["applied_soft_limit_bytes"] == runner.ADDRESS_SPACE_LIMIT_BYTES
    assert metrics["applied_hard_limit_bytes"] == resource.RLIM_INFINITY
    assert metrics["address_space_limit_bytes"] == runner.ADDRESS_SPACE_LIMIT_BYTES
    assert metrics["address_space_limit_kind"] == "RLIMIT_AS"
    assert metrics["observed_memory_kind"] == "peak_rss"
    ledger = json.loads((out / "failure_ledger.json").read_text(encoding="utf-8"))
    assert ledger["abort_code"] == "WALL_TIME_LIMIT_EXCEEDED"
    assert ledger["supervisor_status"] == "timeout"
    assert ledger["no_automatic_regeneration"] is True
    assert ledger["no_automatic_retry"] is True
    assert ledger["completed_count"] == 0
    assert ledger["not_run_count"] == 4
    assert (out / "supervisor_failure.json").is_file()
    progress_before = (out / "progress.json").read_bytes()
    ledger_before = (out / "failure_ledger.json").read_bytes()
    claim_before = (tmp_path / "claim.json").read_bytes()

    second = _run_cli(*common, env=env)
    assert second.returncode == cli.EXIT_APPROVAL_FAILED
    assert json.loads(second.stdout)["error_code"] == runner.CLAIM_ALREADY_CONSUMED
    assert (out / "progress.json").read_bytes() == progress_before
    assert (out / "failure_ledger.json").read_bytes() == ledger_before
    assert (tmp_path / "claim.json").read_bytes() == claim_before


def test_cli_synthetic_delay_hook_is_ignored_without_synthetic_qa(
    tmp_path: Path,
) -> None:
    approval_path, sha = _cli_synthetic_approval(tmp_path)
    env = os.environ.copy()
    env[worker.SYNTHETIC_DELAY_ENV] = "30"
    result = _run_cli(
        "--approval",
        str(approval_path),
        "--approval-sha256",
        sha,
        "--claim-path",
        str(tmp_path / "claim.json"),
        "--output-dir",
        str(tmp_path / "out"),
        "--candidate-input-dir",
        str(tmp_path / "inputs"),
        "--complex-pdb",
        str(tmp_path / "complex.pdb"),
        "--frame-freeze",
        str(tmp_path / "ff.json"),
        "--reference-mapping",
        str(tmp_path / "rm.json"),
        "--json",
        "--wall-seconds",
        "30",
        env=env,
    )
    assert result.returncode == cli.EXIT_APPROVAL_FAILED
    assert result.returncode != worker.EXIT_WALL_TIMEOUT
    assert json.loads(result.stdout)["exit_code"] == cli.EXIT_APPROVAL_FAILED
    assert not (tmp_path / "claim.json").exists()


def test_runner_candidate_boundary_checkpoint_records_completed_and_not_run(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    seen: list[str] = []
    fail_after_first = {"armed": False}

    def on_load(candidate_id: str) -> None:
        seen.append(candidate_id)
        if fail_after_first["armed"]:
            raise KeyboardInterrupt("simulated supervisor kill")
        fail_after_first["armed"] = True

    loader = SyntheticCASFLoader(ligand, on_load=on_load)
    inputs = runner.SF1ABindingInputs(
        candidate_set=runner.build_candidate_set_for_approval(approval),
        casf_loader=loader,
        complex_provider=SyntheticComplexProvider(receptor, reference),
    )
    instance = runner.SF1APreparationRunner(
        approval,
        binding_inputs=inputs,
        claim_path=tmp_path / "claim.json",
        output_dir=tmp_path / "out",
        source_paths=source_paths,
    )
    with pytest.raises(KeyboardInterrupt):
        instance.run()
    assert seen == ["1gpk_159", "1gpk_182"]
    assert (tmp_path / "claim.json").is_file()
    assert not (tmp_path / "out" / "result.json").exists()
    progress = json.loads(
        (tmp_path / "out" / "progress.json").read_text(encoding="utf-8")
    )
    assert progress["phase"] == "after_candidate_1"
    statuses = {row["candidate_id"]: row["status"] for row in progress["candidates"]}
    assert statuses == {
        "1gpk_159": "COMPLETED",
        "1gpk_182": "NOT_RUN",
        "1gpk_194": "NOT_RUN",
        "1gpk_231": "NOT_RUN",
    }
    assert progress["completed_count"] == 1
    assert progress["not_run_count"] == 3
    assert (tmp_path / "out" / "candidate_arrays" / "1gpk_159.json").is_file()
