"""Static description of the single commercial wheel's shipped assets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

PRODUCT_PACKAGES = (
    "api",
    "betelgeuze_app",
    "betelgeuze_engine_v2",
    "betelgeuze_product",
    "config",
    "viewer",
)
PRODUCT_MATRIX = "config/product_capability_matrix.yaml"
VIEWER_ASSETS = (
    "viewer/index.html",
    "viewer/app.js",
    "viewer/style.css",
    "viewer/vendor/manifest.json",
)
COMMERCIAL_VIEWER_ASSETS = ("viewer/commercial_bridge.js",)


def product_root() -> Path:
    """Return the directory that contains the shipped product packages."""

    return Path(__file__).resolve().parents[1]


def packaging_manifest() -> dict[str, Any]:
    """Report which shipped package roots and static assets are present."""

    root = product_root()
    packages = {name: (root / name).is_dir() for name in PRODUCT_PACKAGES}
    assets = {name: (root / name).is_file() for name in VIEWER_ASSETS}
    assets.update(
        {name: (root / name).is_file() for name in COMMERCIAL_VIEWER_ASSETS}
    )
    assets[PRODUCT_MATRIX] = (root / PRODUCT_MATRIX).is_file()
    index_path = root / "viewer/index.html"
    index_text = index_path.read_text(encoding="utf-8") if index_path.is_file() else ""
    required_assets = list(VIEWER_ASSETS)
    if "commercial_bridge.js" in index_text:
        required_assets.extend(COMMERCIAL_VIEWER_ASSETS)
    complete = all(packages.values()) and all(
        assets[name] for name in required_assets
    ) and assets[PRODUCT_MATRIX]
    return {
        "root": str(root),
        "packages": packages,
        "assets": assets,
        "complete": complete,
    }
