"""Independent QA (Wave 9): REV7 digest vs reference-mapping JSON artifact SHA.

Synthetic-only: fixture JSON files are generated in ``tmp_path``.  No real CASF
file is opened and no scorer is called.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from betelgeuze_engine_v2.docking import r7_1gpk_complex_provider as provider
from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner

from .test_r7_independent_wave9_fixtures import (
    REV7_REFERENCE_MAPPING_SHA256,
    sha256_bytes,
    write_synthetic_fixtures,
)


def _provider(
    fixtures: dict[str, Any],
    *,
    rev7: str = REV7_REFERENCE_MAPPING_SHA256,
    artifact: str | None = None,
    mapping_path: Path | None = None,
) -> provider.FrozenPDBComplexProvider:
    return provider.FrozenPDBComplexProvider(
        fixtures["complex_pdb"],
        expected_complex_sha256=fixtures["complex_sha"],
        frame_freeze_path=fixtures["frame_freeze"],
        expected_frame_freeze_sha256=fixtures["frame_freeze_sha"],
        reference_mapping_path=mapping_path or fixtures["reference_mapping"],
        expected_reference_mapping_sha256=rev7,
        expected_reference_mapping_artifact_sha256=(
            fixtures["reference_mapping_sha"] if artifact is None else artifact
        ),
    )


def test_distinct_rev7_digest_and_artifact_sha_are_accepted(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    assert fixtures["reference_mapping_sha"] != REV7_REFERENCE_MAPPING_SHA256

    provider_instance = _provider(fixtures)
    frozen = provider_instance.load()

    assert frozen.reference_mapping_sha256 == REV7_REFERENCE_MAPPING_SHA256
    assert (
        provider_instance.report["reference_mapping_artifact_sha256"]
        == fixtures["reference_mapping_sha"]
    )


def test_rev7_digest_passed_as_artifact_sha_is_rejected(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)

    with pytest.raises(prep.PreparationError) as info:
        _provider(fixtures, artifact=REV7_REFERENCE_MAPPING_SHA256).load()
    assert info.value.code == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_artifact_sha_passed_as_rev7_digest_is_rejected(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)

    with pytest.raises(prep.PreparationError) as info:
        _provider(fixtures, rev7=fixtures["reference_mapping_sha"])
    assert info.value.code == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_both_identities_swapped_is_rejected(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)

    with pytest.raises(prep.PreparationError) as info:
        _provider(
            fixtures,
            rev7=fixtures["reference_mapping_sha"],
            artifact=REV7_REFERENCE_MAPPING_SHA256,
        )
    assert info.value.code == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_equal_rev7_and_artifact_identities_are_rejected(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)

    with pytest.raises(prep.PreparationError) as info:
        _provider(fixtures, artifact=REV7_REFERENCE_MAPPING_SHA256)
    assert info.value.code == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_artifact_with_rev7_field_replaced_by_artifact_sha_is_rejected(
    tmp_path: Path,
) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    raw = json.loads(fixtures["reference_mapping"].read_text(encoding="utf-8"))
    raw["rev7_reference_mapping_sha256"] = fixtures["reference_mapping_sha"]
    blob = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("utf-8")
    swapped = tmp_path / "artifact-with-swapped-rev7.json"
    swapped.write_bytes(blob)
    artifact_sha = sha256_bytes(blob)
    fixtures["reference_mapping_sha"] = artifact_sha

    with pytest.raises(prep.PreparationError) as info:
        _provider(fixtures, mapping_path=swapped).load()
    assert info.value.code == runner.REFERENCE_MAPPING_SHA_MISMATCH


def test_artifact_for_another_frame_is_rejected(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    raw = json.loads(fixtures["reference_mapping"].read_text(encoding="utf-8"))
    raw["frame_freeze_sha256"] = "b" * 64
    blob = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("utf-8")
    tampered = tmp_path / "artifact-other-frame.json"
    tampered.write_bytes(blob)
    fixtures["reference_mapping_sha"] = sha256_bytes(blob)

    with pytest.raises(prep.PreparationError) as info:
        _provider(fixtures, mapping_path=tampered).load()
    assert info.value.code == runner.REFERENCE_MAPPING_SHA_MISMATCH
