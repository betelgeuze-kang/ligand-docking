from __future__ import annotations

from pathlib import Path
import zipfile

from tools import verify_phase2_1_packaging as verify


ROOT = Path(__file__).resolve().parents[2]
MATRIX_BYTES = b"schema_version: test\n"


def _write_wheel(
    path: Path,
    *,
    script: str = "betelgeuze-dock = betelgeuze_product.docking_cli:main",
    include_config: bool = True,
) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        if include_config:
            archive.writestr("config/product_capability_matrix.yaml", MATRIX_BYTES)
        archive.writestr(
            "betelgeuze_md_product-0.1.0.dist-info/entry_points.txt",
            f"[console_scripts]\n{script}\n",
        )
    return path


def test_product_and_engine_pyprojects_declare_distinct_owners() -> None:
    contract = verify.read_pyproject_contract(ROOT)
    assert contract["errors"] == []
    assert contract["root_scripts"]["betelgeuze-dock"] == verify.PRODUCT_DOCK
    assert contract["engine_scripts"]["betelgeuze-engine-v2"] == verify.ENGINE_DOCK
    assert (
        contract["engine_scripts"]["betelgeuze-engine-v2-standalone"]
        == verify.ENGINE_STANDALONE
    )
    assert "betelgeuze-dock" not in contract["engine_scripts"]
    assert contract["duplicate_scripts"] == []
    assert contract["config_package_declared"] is True
    assert contract["config_package_data"] == ["product_capability_matrix.yaml"]
    assert contract["engine_v2_in_product_package_find"] == ["betelgeuze_engine_v2*"]


def test_root_wheel_validator_accepts_config_and_product_script(tmp_path: Path) -> None:
    wheel = _write_wheel(tmp_path / "valid.whl")
    report = verify.validate_root_wheel(wheel, MATRIX_BYTES)
    assert report["errors"] == []
    assert report["config_asset_present"] is True
    assert report["config_asset_matches_source"] is True
    assert report["entry_points"]["betelgeuze-dock"] == verify.PRODUCT_DOCK


def test_root_wheel_validator_rejects_missing_or_stale_config(tmp_path: Path) -> None:
    missing = verify.validate_root_wheel(
        _write_wheel(tmp_path / "missing.whl", include_config=False),
        MATRIX_BYTES,
    )
    assert "config/product_capability_matrix.yaml" in missing["errors"][0]

    stale = verify.validate_root_wheel(
        _write_wheel(tmp_path / "stale.whl"),
        b"different\n",
    )
    assert "differs from the source" in stale["errors"][0]


def test_root_wheel_validator_rejects_engine_owned_commands(tmp_path: Path) -> None:
    wrong_dock = verify.validate_root_wheel(
        _write_wheel(
            tmp_path / "wrong-dock.whl",
            script="betelgeuze-dock = betelgeuze_engine_v2.standalone_cli:main",
        ),
        MATRIX_BYTES,
    )
    assert "not product-owned" in wrong_dock["errors"][0]

    leaked = verify.validate_root_wheel(
        _write_wheel(
            tmp_path / "leaked.whl",
            script=(
                "betelgeuze-dock = betelgeuze_product.docking_cli:main\n"
                "betelgeuze-engine-v2 = betelgeuze_engine_v2.cli_dispatch:main"
            ),
        ),
        MATRIX_BYTES,
    )
    assert "unexpectedly declares betelgeuze-engine-v2" in leaked["errors"][0]
