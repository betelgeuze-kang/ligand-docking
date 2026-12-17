"""R7-1A-2 REV4: batch control, metadata persistence and abort contract (synthetic)."""

from __future__ import annotations

import hashlib
import pickle
from pathlib import Path

import pytest

import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "r7"))

from betelgeuze_engine_v2.docking.isolated_pickle_loader import (  # noqa: E402
    IsolatedPickleError,
    IsolationUnavailableError,
    PayloadDigestMismatchError,
    PayloadFormatMismatchError,
    os_isolation_available,
)
from betelgeuze_engine_v2.docking.loader_identity import (  # noqa: E402
    LoaderIdentityError,
)

import run_compatibility_batch as batch  # noqa: E402

USER_SITE = str(Path.home() / ".local/lib/python3.10/site-packages")
HEADER = "# target\tfile\tsha256\tbytes\theader8\tsha_group\tduplicate_of\trole"

ELEMENT = {
    "atoms": 4,
    "heavy_atoms": 3,
    "bonds": 3,
    "conformers": 1,
    "elements": {"C": 3, "O": 1},
    "has_hydrogens": False,
    "all_conformers_3d": True,
    "coords_finite": True,
    "coords_shape_ok": True,
}
METADATA = {"shape": "mol_pair", "elements": [dict(ELEMENT), dict(ELEMENT)],
            "roles": ["UNVERIFIED", "UNVERIFIED"]}


def _manifest(tmp_path: Path, rows: list[tuple[str, str]]) -> tuple[Path, str]:
    path = tmp_path / "manifest.tsv"
    lines = [HEADER]
    for target, name in rows:
        sha = hashlib.sha256(name.encode()).hexdigest()
        lines.append(f"{target}\t{name}\t{sha}\t10\t8004953e\tg1\t-\tnumbered_candidate")
    path.write_text("\n".join(lines) + "\n")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


class FakeIdentity:
    inspector_sha256 = "i" * 64


def _runtime(_user_site: str) -> dict[str, str]:
    return {"rdkit_init_sha256": "r" * 64, "rdkit_rdchem_so_sha256": "n" * 64}


def _loader_factory(**overrides):
    calls: list[str] = []

    def loader(path, *, expected_sha256, user_site, timeout_seconds):
        calls.append(str(path))
        override = overrides.get(Path(path).name)
        if override is not None:
            raise override
        metadata = overrides.get("metadata")
        return dict(metadata if metadata is not None else METADATA)

    loader.calls = calls  # type: ignore[attr-defined]
    return loader


def _run(tmp_path, manifest, sha, loader=None, clock=None, **overrides):
    kwargs = dict(
        manifest_path=manifest,
        data_dir=tmp_path,
        out_dir=tmp_path / "out",
        run_id="run-a",
        user_site=USER_SITE,
        loader=loader or _loader_factory(),
        identity_check=lambda: FakeIdentity(),
        runtime_check=_runtime,
        isolation_check=lambda: True,
        expected_manifest_sha=sha,
    )
    kwargs.update(overrides)
    if clock is not None:
        kwargs["clock"] = clock
    return batch.run_batch(**kwargs)


def _statuses(tmp_path: Path) -> list[str]:
    rows = (tmp_path / "out" / "run-run-a.rows.tsv").read_text().splitlines()[1:]
    return [line.split("\t")[2] for line in rows]


def test_pass_path_persists_verified_metadata_for_every_row(tmp_path: Path) -> None:
    manifest, sha = _manifest(tmp_path, [("1gpk", "a1"), ("1gpk", "a2"), ("2xb8", "b1")])
    record = _run(tmp_path, manifest, sha)
    assert record["status"] == "COMPLETED"
    assert record["completed"] == 3
    assert record["elapsed_seconds"] >= 0

    rows = (tmp_path / "out" / "run-run-a.rows.tsv").read_text().splitlines()
    assert len(rows) == 4
    for line in rows[1:]:
        _, _, status, _, metadata_json = line.split("\t")
        assert status == "PASS"
        import json

        stored = json.loads(metadata_json)
        assert stored["shape"] == "mol_pair"
        assert [element["atoms"] for element in stored["elements"]] == [4, 4]
        assert stored["roles"] == ["UNVERIFIED", "UNVERIFIED"]


def test_metadata_defects_become_a_failed_row_and_the_batch_continues(tmp_path: Path) -> None:
    bad = {"shape": "mol_pair",
           "elements": [{**ELEMENT, "coords_finite": False}, dict(ELEMENT)],
           "roles": ["UNVERIFIED", "UNVERIFIED"]}
    loader = _loader_factory(metadata=bad)
    manifest, sha = _manifest(tmp_path, [("1gpk", "a1"), ("2xb8", "b1")])
    record = _run(tmp_path, manifest, sha, loader=loader)
    assert record["failed"] == 2
    assert record["status"] == "COMPLETED_WITH_FAILURES"
    assert _statuses(tmp_path) == ["FAILED", "FAILED"]
    detail = (tmp_path / "out" / "run-run-a.rows.tsv").read_text()
    assert "metadata: element[0] has non-finite coordinates" in detail


def test_format_mismatch_stops_only_its_target(tmp_path: Path) -> None:
    loader = _loader_factory(a1=PayloadFormatMismatchError("expected tuple[2], got tuple[3]"))
    manifest, sha = _manifest(tmp_path, [("1gpk", "a1"), ("1gpk", "a2"), ("2xb8", "b1")])
    record = _run(tmp_path, manifest, sha, loader=loader)
    assert record["status"] == "COMPLETED_WITH_FAILURES"
    assert record["format_mismatch"] == 1
    assert record["not_run"] == 1
    assert record["completed"] == 1
    assert _statuses(tmp_path) == ["FORMAT_MISMATCH", "NOT_RUN", "PASS"]


def test_digest_mismatch_aborts_the_whole_batch_immediately(tmp_path: Path) -> None:
    loader = _loader_factory(a1=PayloadDigestMismatchError("payload bytes do not match"))
    manifest, sha = _manifest(tmp_path, [("1gpk", "a1"), ("1gpk", "a2"), ("2xb8", "b1")])
    record = _run(tmp_path, manifest, sha, loader=loader)
    assert record["status"] == "ABORTED_INTEGRITY"
    assert "PayloadDigestMismatchError" in str(record["abort_reason"])
    assert len(loader.calls) == 1  # type: ignore[attr-defined]
    assert _statuses(tmp_path) == ["FAILED", "NOT_RUN", "NOT_RUN"]


def test_identity_mismatch_mid_run_aborts_the_batch(tmp_path: Path) -> None:
    loader = _loader_factory(a1=LoaderIdentityError("child loaded a different rdkit"))
    manifest, sha = _manifest(tmp_path, [("1gpk", "a1"), ("2xb8", "b1")])
    record = _run(tmp_path, manifest, sha, loader=loader)
    assert record["status"] == "ABORTED_INTEGRITY"
    assert len(loader.calls) == 1  # type: ignore[attr-defined]


def test_isolation_failure_mid_run_aborts_the_batch(tmp_path: Path) -> None:
    loader = _loader_factory(a1=IsolationUnavailableError("bubblewrap vanished"))
    manifest, sha = _manifest(tmp_path, [("1gpk", "a1"), ("2xb8", "b1")])
    record = _run(tmp_path, manifest, sha, loader=loader)
    assert record["status"] == "ABORTED_INTEGRITY"


def test_second_execution_with_the_same_run_id_is_refused(tmp_path: Path) -> None:
    manifest, sha = _manifest(tmp_path, [("1gpk", "a1")])
    _run(tmp_path, manifest, sha)
    with pytest.raises(batch.ClaimError):
        _run(tmp_path, manifest, sha)


def test_budget_exhaustion_marks_remaining_rows_not_run(tmp_path: Path) -> None:
    loader = _loader_factory()
    manifest, sha = _manifest(tmp_path, [("1gpk", "a1"), ("1gpk", "a2"), ("2xb8", "b1")])
    clock_values = iter([0.0, 0.0, 700.0, 700.0])
    record = _run(tmp_path, manifest, sha, loader=loader, clock=lambda: next(clock_values))
    assert record["status"] == "ABORTED_BUDGET"
    assert record["completed"] == 1
    assert record["not_run"] == 2
    assert len(loader.calls) == 1  # type: ignore[attr-defined]
    assert _statuses(tmp_path) == ["PASS", "NOT_RUN", "NOT_RUN"]


def test_remaining_time_becomes_the_per_file_timeout(tmp_path: Path) -> None:
    seen: list[float] = []

    def loader(path, *, expected_sha256, user_site, timeout_seconds):
        seen.append(timeout_seconds)
        if len(seen) == 2:
            raise IsolatedPickleError("isolated loader timed out")
        return dict(METADATA)

    manifest, sha = _manifest(tmp_path, [("1gpk", "a1"), ("2xb8", "b1")])
    clock_values = iter([0.0, 0.0, 590.0, 591.0])
    record = _run(tmp_path, manifest, sha, loader=loader, clock=lambda: next(clock_values))
    assert seen == [pytest.approx(30.0), pytest.approx(10.0)]
    assert record["status"] == "ABORTED_BUDGET"
    assert _statuses(tmp_path) == ["PASS", "NOT_RUN"]


def test_every_row_is_flushed_before_the_run_finishes(tmp_path: Path) -> None:
    manifest, sha = _manifest(tmp_path, [("1gpk", "a1"), ("2xb8", "b1")])
    _run(tmp_path, manifest, sha)
    record = (tmp_path / "out" / "run-run-a.json").read_text()
    assert '"status": "COMPLETED"' in record
    assert '"elapsed_seconds"' in record


def test_preflight_abort_keeps_rows_file_and_elapsed(tmp_path: Path) -> None:
    manifest, sha = _manifest(tmp_path, [("1gpk", "a1"), ("2xb8", "b1")])

    def reject():
        raise LoaderIdentityError("runtime identity does not match the pinned audit")

    record = _run(tmp_path, manifest, sha, identity_check=reject)
    assert record["status"] == "ABORTED_PREFLIGHT"
    assert record["not_run"] == 2
    assert record["elapsed_seconds"] >= 0
    assert _statuses(tmp_path) == ["NOT_RUN", "NOT_RUN"]


def test_main_returns_three_when_the_run_id_is_already_claimed(tmp_path: Path) -> None:
    manifest, _ = _manifest(tmp_path, [("1gpk", "a1")])
    batch.claim_run(tmp_path / "out", "fixed")
    code = batch.main([
        "--manifest", str(manifest),
        "--data-dir", str(tmp_path),
        "--out-dir", str(tmp_path / "out"),
        "--run-id", "fixed",
        "--user-site", "/none",
    ])
    assert code == 3


# --- real entry point through the real batch runner (synthetic 2-Mol tuple) ---------

def _mol_pair_payload(tuple_size: int = 2) -> bytes:
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("CCO"))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    return pickle.dumps(tuple(mol for _ in range(tuple_size)))


@pytest.mark.skipif(not os_isolation_available(),
                    reason="requires OS isolation; the approval gate is asserted in the loader suite")
def test_real_runner_loads_a_two_mol_tuple_and_replays_its_metadata(tmp_path: Path) -> None:
    import json

    payload = _mol_pair_payload(2)
    path = tmp_path / "candidate"
    path.write_bytes(payload)
    sha = hashlib.sha256(payload).hexdigest()
    manifest = tmp_path / "manifest.tsv"
    manifest.write_text(HEADER + f"\n1gpk\tcandidate\t{sha}\t{len(payload)}\t8004953e\tg1\t-\tnumbered_candidate\n")
    manifest_sha = hashlib.sha256(manifest.read_bytes()).hexdigest()
    record = batch.run_batch(
        manifest_path=manifest,
        data_dir=tmp_path,
        out_dir=tmp_path / "out",
        run_id="real-a",
        user_site=USER_SITE,
        budget_seconds=120.0,
        expected_manifest_sha=manifest_sha,
    )
    assert record["status"] == "COMPLETED", record.get("abort_reason")
    assert record["completed"] == 1
    line = (tmp_path / "out" / "run-real-a.rows.tsv").read_text().splitlines()[1]
    _, _, status, _, metadata_json = line.split("\t")
    assert status == "PASS"
    stored = json.loads(metadata_json)
    assert stored["shape"] == "mol_pair"
    assert len(stored["elements"]) == 2
    assert stored["elements"][0]["atoms"] == 9
    assert stored["elements"][0]["all_conformers_3d"] is True
    assert stored["elements"][0]["coords_finite"] is True
    assert stored["roles"] == ["UNVERIFIED", "UNVERIFIED"]
    assert "identity" in stored


@pytest.mark.skipif(not os_isolation_available(),
                    reason="requires OS isolation; the approval gate is asserted in the loader suite")
def test_real_runner_turns_a_real_tuple_violation_into_a_target_stop(tmp_path: Path) -> None:
    payload = _mol_pair_payload(3)
    path = tmp_path / "candidate"
    path.write_bytes(payload)
    sha = hashlib.sha256(payload).hexdigest()
    manifest = tmp_path / "manifest.tsv"
    manifest.write_text(HEADER + f"\n1gpk\tcandidate\t{sha}\t{len(payload)}\t8004953e\tg1\t-\tnumbered_candidate\n")
    manifest_sha = hashlib.sha256(manifest.read_bytes()).hexdigest()
    record = batch.run_batch(
        manifest_path=manifest,
        data_dir=tmp_path,
        out_dir=tmp_path / "out",
        run_id="real-b",
        user_site=USER_SITE,
        budget_seconds=120.0,
        expected_manifest_sha=manifest_sha,
    )
    assert record["format_mismatch"] == 1
    assert record["completed"] == 0
    rows = (tmp_path / "out" / "run-real-b.rows.tsv").read_text().splitlines()[1:]
    assert [line.split("\t")[2] for line in rows] == ["FORMAT_MISMATCH"]
