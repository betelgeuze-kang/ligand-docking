"""Pinned loader identity: inspector, RDKit init and native extension.

Real external pickles must be loaded only with an identity that matches these pins.
``isolated_pickle_loader.load_frozen_candidate`` verifies the pins before reading any
bytes and aborts when isolation or identity cannot be established.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path

RDKIT_INIT_PATH = "/home/betelgeuze/.local/lib/python3.10/site-packages/rdkit/__init__.py"
RDKIT_RDCHEM_SO_PATH = "/home/betelgeuze/.local/lib/python3.10/site-packages/rdkit/Chem/rdchem.so"
DEFAULT_INSPECTOR_PATH = Path(__file__).with_name("rdkit_object_inspector.py")
#: The coordinate inspector executed by the correspondence runner is a distinct
#: file from the metadata inspector above; it carries its own path + SHA pin.
COORDINATE_INSPECTOR_PATH = (
    Path(__file__).resolve().parents[2] / "tools" / "r7" / "coordinate_inspector.py"
)

PINNED: dict[str, str] = {
    "inspector_sha256": "33b1a08e0551abd2a7f3c53864782d72df2ce598980165495f6676c9a8bf11a3",
    "rdkit_init_sha256": "e987eae7024995c10c605b3f101e7e5b49423280578cca2ce703487c4c5bbb82",
    "rdkit_rdchem_so_sha256": "9727242a39db4bf5d4b4a89d262e2847a509ba8b091bcd5a25321faaf2828cc1",
}


COORDINATE_INSPECTOR_PINNED: dict[str, str] = {
    "inspector_path": str(COORDINATE_INSPECTOR_PATH),
    "inspector_sha256": "d3df496836a54474223335d3517bc5e174361db0307b9c37f5e6088b756651e8",
}


class LoaderIdentityError(RuntimeError):
    """The loader identity does not match the pinned audit values."""


def runtime_identity(user_site: str | Path) -> dict[str, str]:
    """Filesystem identity of the RDKit runtime a child can import from ``user_site``."""

    base = Path(user_site)
    init = base / "rdkit" / "__init__.py"
    native = base / "rdkit" / "Chem" / "rdchem.so"
    for path in (init, native):
        if not path.is_file():
            raise LoaderIdentityError(f"approved runtime file is missing: {path}")
    return {
        "rdkit_init_path": str(init),
        "rdkit_init_sha256": _sha256(init),
        "rdkit_rdchem_so_path": str(native),
        "rdkit_rdchem_so_sha256": _sha256(native),
    }


def assert_runtime_matches(user_site: str | Path) -> dict[str, str]:
    """Reject any runtime whose files differ from the pinned audit identity."""

    identity = runtime_identity(user_site)
    if identity["rdkit_init_sha256"] != PINNED["rdkit_init_sha256"]:
        raise LoaderIdentityError("rdkit __init__.py does not match the pinned runtime")
    if identity["rdkit_rdchem_so_sha256"] != PINNED["rdkit_rdchem_so_sha256"]:
        raise LoaderIdentityError("rdkit rdchem.so does not match the pinned runtime")
    return identity


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class LoaderIdentity:
    inspector_path: Path
    inspector_sha256: str
    rdkit_init_sha256: str
    rdkit_rdchem_so_sha256: str

    def as_dict(self) -> dict[str, str]:
        return {
            "inspector_path": str(self.inspector_path),
            "inspector_sha256": self.inspector_sha256,
            "rdkit_init_sha256": self.rdkit_init_sha256,
            "rdkit_rdchem_so_sha256": self.rdkit_rdchem_so_sha256,
        }


def current_identity(inspector_path: Path | None = None) -> LoaderIdentity:
    inspector = Path(inspector_path) if inspector_path else DEFAULT_INSPECTOR_PATH
    return LoaderIdentity(
        inspector_path=inspector,
        inspector_sha256=_sha256(inspector),
        rdkit_init_sha256=_sha256(Path(RDKIT_INIT_PATH)),
        rdkit_rdchem_so_sha256=_sha256(Path(RDKIT_RDCHEM_SO_PATH)),
    )


def assert_pinned(identity: LoaderIdentity) -> None:
    actual = {
        "inspector_sha256": identity.inspector_sha256,
        "rdkit_init_sha256": identity.rdkit_init_sha256,
        "rdkit_rdchem_so_sha256": identity.rdkit_rdchem_so_sha256,
    }
    mismatched = [key for key, value in PINNED.items() if actual.get(key) != value]
    if mismatched:
        raise LoaderIdentityError(
            "loader identity mismatch: " + ", ".join(sorted(mismatched))
        )


def verify_default_identity() -> LoaderIdentity:
    identity = current_identity()
    assert_pinned(identity)
    return identity


def coordinate_inspector_identity(path: str | Path | None = None) -> dict[str, str]:
    """Filesystem identity of the coordinate inspector that will be executed."""
    target = Path(path) if path is not None else COORDINATE_INSPECTOR_PATH
    if not target.is_file():
        raise LoaderIdentityError(f"pinned coordinate inspector is missing: {target}")
    return {
        "inspector_path": str(target.resolve()),
        "inspector_sha256": _sha256(target),
    }


def verify_coordinate_inspector_pin(path: str | Path | None = None) -> dict[str, str]:
    """Check the actual coordinate-inspector file on disk against its pin."""
    actual = coordinate_inspector_identity(path)
    if actual["inspector_path"] != COORDINATE_INSPECTOR_PINNED["inspector_path"]:
        raise LoaderIdentityError(
            f"coordinate inspector path {actual['inspector_path']!r} does not match "
            "the pinned coordinate inspector path"
        )
    if actual["inspector_sha256"] != COORDINATE_INSPECTOR_PINNED["inspector_sha256"]:
        raise LoaderIdentityError(
            "coordinate inspector SHA256 does not match the pinned coordinate inspector"
        )
    return actual


def validate_coordinate_inspector_runtime(
    reported: object,
    *,
    disk_path: str | Path | None = None,
) -> dict[str, str]:
    """Require child-reported inspector path/SHA to equal the pinned identity.

    The reported values are never trusted on their own: the file on disk at the
    pinned path is re-hashed and must also match the pin. Missing reported
    fields or any mismatch fail closed with :class:`LoaderIdentityError`.
    """
    disk = verify_coordinate_inspector_pin(disk_path)
    if not isinstance(reported, dict):
        raise LoaderIdentityError(
            "isolated child did not report the coordinate inspector path/SHA"
        )
    reported_path = str(reported.get("inspector_path") or "")
    reported_sha = str(reported.get("inspector_sha256") or "")
    if not reported_path or not reported_sha:
        raise LoaderIdentityError(
            "isolated child runtime report is missing inspector_path/inspector_sha256"
        )
    try:
        resolved = str(Path(reported_path).resolve())
    except OSError as exc:
        raise LoaderIdentityError(
            f"isolated child reported an unresolvable inspector path: {reported_path!r}"
        ) from exc
    if resolved != disk["inspector_path"]:
        raise LoaderIdentityError(
            "isolated child executed a different inspector path than the pinned "
            "coordinate inspector"
        )
    if reported_sha != COORDINATE_INSPECTOR_PINNED["inspector_sha256"]:
        raise LoaderIdentityError(
            "isolated child reported a different inspector SHA256 than the pinned "
            "coordinate inspector"
        )
    if reported_sha != disk["inspector_sha256"]:
        raise LoaderIdentityError(
            "isolated child reported an inspector SHA256 that differs from the file on disk"
        )
    return disk


__all__ = [
    "COORDINATE_INSPECTOR_PATH",
    "COORDINATE_INSPECTOR_PINNED",
    "DEFAULT_INSPECTOR_PATH",
    "LoaderIdentity",
    "LoaderIdentityError",
    "PINNED",
    "RDKIT_INIT_PATH",
    "RDKIT_RDCHEM_SO_PATH",
    "assert_pinned",
    "coordinate_inspector_identity",
    "current_identity",
    "validate_coordinate_inspector_runtime",
    "verify_coordinate_inspector_pin",
    "verify_default_identity",
]
