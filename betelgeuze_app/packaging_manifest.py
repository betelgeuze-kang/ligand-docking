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


def product_root() -> Path:
    """Return the directory that contains the shipped product packages."""

    return Path(__file__).resolve().parents[1]


def packaging_manifest() -> dict[str, Any]:
    """Report which shipped package roots and static assets are present."""

    root = product_root()
    packages = {name: (root / name).is_dir() for name in PRODUCT_PACKAGES}
    assets = {name: (root / name).is_file() for name in VIEWER_ASSETS}
    assets[PRODUCT_MATRIX] = (root / PRODUCT_MATRIX).is_file()
    return {
        "root": str(root),
        "packages": packages,
        "assets": assets,
        "complete": all(packages.values()) and all(assets.values()),
    }
