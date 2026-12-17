"""R7-0 external-posed candidate contract: provenance, denominators, static bytes only."""

from __future__ import annotations

from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking.external_candidate_contract import (
    EXTERNAL_CANDIDATE_CONTRACT,
    ExternalCandidateBatch,
    ExternalCandidateContractError,
    ExternalCandidateSource,
    inspect_posed_pickle,
)

_MANIFEST = Path(__file__).resolve().parents[2] / "docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv"


def _source(**overrides: object) -> ExternalCandidateSource:
    values = {
        "target_id": "3uo4",
        "file_name": "3uo4_822",
        "sha256": "a" * 64,
        "size_bytes": 100,
        "header8_hex": "8004953e13000000",
    }
    values.update(overrides)
    return ExternalCandidateSource(**values)  # type: ignore[arg-type]


def _numbered_rows(target: str) -> list[ExternalCandidateSource]:
    rows: list[ExternalCandidateSource] = []
    for line in _MANIFEST.read_text().splitlines():
        if line.startswith("#"):
            continue
        parts = line.split("\t")
        if parts[0] != target or parts[7] != "numbered_candidate":
            continue
        rows.append(
            ExternalCandidateSource(
                target_id=parts[0],
                file_name=parts[1],
                sha256=parts[2],
                size_bytes=int(parts[3]),
                header8_hex=parts[4],
            )
        )
    return rows


def test_inspect_posed_pickle_reads_bytes_only(tmp_path: Path) -> None:
    path = tmp_path / "candidate"
    path.write_bytes(b"\x80\x04" + b"\x00" * 20)
    info = inspect_posed_pickle(path)
    assert info["size_bytes"] == 22
    assert info["header8_hex"].startswith("8004")
    assert len(str(info["sha256"])) == 64

    text = tmp_path / "text-sdf"
    text.write_text("$$$$\n")
    with pytest.raises(ExternalCandidateContractError, match="pickle protocol-4"):
        inspect_posed_pickle(text)


def test_source_refuses_engine_search_receipts() -> None:
    with pytest.raises(ExternalCandidateContractError, match="engine search receipt"):
        _source(engine_search_receipt_sha256="b" * 64)


def test_source_validation_rejects_bad_provenance() -> None:
    with pytest.raises(ExternalCandidateContractError, match="target_id"):
        _source(target_id="3UO4")
    with pytest.raises(ExternalCandidateContractError, match="bare file name"):
        _source(file_name="../3uo4_822")
    with pytest.raises(ExternalCandidateContractError, match="sha256"):
        _source(sha256="A" * 64)
    with pytest.raises(ExternalCandidateContractError, match="size_bytes"):
        _source(size_bytes=0)
    with pytest.raises(ExternalCandidateContractError, match="protocol-4 magic"):
        _source(header8_hex="8005153e13000000")


def test_batch_requires_exact_original_denominator() -> None:
    first = _source()
    second = _source(file_name="3uo4_950", sha256="d" * 64)
    with pytest.raises(ExternalCandidateContractError, match="original_denominator"):
        ExternalCandidateBatch(
            target_id="3uo4",
            candidates=(first, second),
            original_denominator=3,
        )


def test_batch_counts_byte_duplicates_separately() -> None:
    duplicate = _source(file_name="3uo4_950")
    batch = ExternalCandidateBatch(
        target_id="3uo4",
        candidates=(_source(), duplicate),
        original_denominator=2,
    )
    assert batch.unique_sha_denominator == 1
    assert batch.original_denominator == 2


def test_frozen_manifest_denominators_match_the_freeze() -> None:
    expected = {"1gpk": 64, "2xb8": 69, "3b27": 71, "4ivc": 71, "3uo4": 85}
    unique = {"1gpk": 64, "2xb8": 69, "3b27": 71, "4ivc": 71, "3uo4": 83}
    for target, denominator in expected.items():
        batch = ExternalCandidateBatch(
            target_id=target,
            candidates=tuple(_numbered_rows(target)),
            original_denominator=denominator,
        )
        assert batch.unique_sha_denominator == unique[target]


def test_contract_constant_is_pinned() -> None:
    assert EXTERNAL_CANDIDATE_CONTRACT == "external-casf-posed-candidate/1.0.0"


def test_source_rejects_cross_target_file_names() -> None:
    with pytest.raises(ExternalCandidateContractError, match="does not belong to its target"):
        _source(file_name="4ivc_100")
    with pytest.raises(ExternalCandidateContractError, match="does not belong to its target"):
        _source(file_name="3uo4_822", role="ligand_alias")
    with pytest.raises(ExternalCandidateContractError, match="does not belong to its target"):
        _source(file_name="3uo4_ligand")
    with pytest.raises(ExternalCandidateContractError, match="role"):
        _source(role="engine_search_candidate")


def test_batch_refuses_alias_members_and_reports_duplicates() -> None:
    alias = _source(file_name="3uo4_ligand", role="ligand_alias")
    with pytest.raises(ExternalCandidateContractError, match="only numbered candidates"):
        ExternalCandidateBatch(
            target_id="3uo4", candidates=(alias,), original_denominator=1
        )

    duplicate = _source(file_name="3uo4_950")
    batch = ExternalCandidateBatch(
        target_id="3uo4",
        candidates=(_source(), duplicate),
        original_denominator=2,
    )
    assert batch.duplicate_groups == ((("a" * 64), ("3uo4_822", "3uo4_950")),)
