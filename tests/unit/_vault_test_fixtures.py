"""Shared isolated vault fixtures for Step 11/12 unit tests (P1-07).

Keeps unit tests completely independent of any live host personal vault under
``~/.betelgeuze/sealed_r5_vault/locked_v1`` while preserving pre-sealing
absence assertions and adding read-only synthetic post-sealing fail-closed tests.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
from typing import Iterator


def make_isolated_pre_sealing_vault(tmp_path: Path, name: str = "isolated_pre_sealing_vault") -> Path:
    """Create an isolated temporary pre-sealing vault directory without ``locked_v1``."""
    vault = tmp_path / name
    vault.mkdir(parents=True, exist_ok=True)
    assert not (vault / "locked_v1").exists()
    return vault


@contextmanager
def synthetic_readonly_post_sealing_vault(
    tmp_path: Path,
    name: str = "synthetic_post_sealing_vault",
) -> Iterator[tuple[Path, Path]]:
    """Create a read-only synthetic ``locked_v1`` vault fixture and restore permissions on exit."""
    vault = tmp_path / name
    locked = vault / "locked_v1"
    truth_dir = locked / "sealed_truth"
    truth_dir.mkdir(parents=True, exist_ok=True)
    sentinel = truth_dir / "synthetic_truth_sentinel.txt"
    sentinel.write_text("SYNTHETIC_READONLY_LOCKED_V1_FIXTURE\n", encoding="utf-8")
    manifest = locked / "LOCK1_SEALED_MANIFEST.sha256"
    manifest.write_text(
        f"{hashlib.sha256(sentinel.read_bytes()).hexdigest()}  sealed_truth/synthetic_truth_sentinel.txt\n",
        encoding="utf-8",
    )
    os.chmod(sentinel, 0o400)
    os.chmod(manifest, 0o400)
    os.chmod(truth_dir, 0o500)
    os.chmod(locked, 0o500)
    try:
        yield vault, locked
    finally:
        for p, mode in (
            (locked, 0o700),
            (truth_dir, 0o700),
            (sentinel, 0o600),
            (manifest, 0o600),
        ):
            if p.exists():
                os.chmod(p, mode)
