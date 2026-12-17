"""Canonical coordinate digests shared by every R6 module.

Before this module existed the pipeline adapter hashed float64 bytes while the joint
relaxation receipt hashed a JSON float list, so the same coordinates produced two
different SHAs.  Both encodings are now defined here and selected by contract, never
mixed silently:

* ``canonical_coordinate_sha256`` — the R6 default.  float64, C-contiguous, little
  endian, row-major ``(N, 3)`` array of the atoms in caller order, no rounding.
* ``legacy_json_coordinate_sha256`` — the encoding used by the
  ``joint-hydrogen-relaxation/1.0.0`` and ``1.1.0`` receipts.  Kept byte-for-byte
  identical so stored receipts remain readable; new payloads never use it.

``coordinate_sha256_for_contract`` picks the encoding a given receipt contract implies,
so a digest is always interpreted with the version that produced it.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence

import torch

__all__ = [
    "COORDINATE_DIGEST_CONTRACT",
    "LEGACY_JSON_COORDINATE_CONTRACTS",
    "RAW_SHA256_PATTERN",
    "canonical_coordinate_sha256",
    "canonical_topology_sha256",
    "coordinate_digest_contract_for",
    "coordinate_sha256_for_contract",
    "legacy_json_coordinate_sha256",
    "normalize_sha256",
]

#: A bare lowercase SHA-256, the format production pipeline receipts already use.
RAW_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def normalize_sha256(value: object, *, name: str = "digest") -> str:
    """Return the canonical ``sha256:<hex>`` form of a receipt digest.

    Boundaries accept both encodings the two sides of the product already emit:
    the production ``DockingPipelineResultV1.receipt_sha256`` (bare 64 lowercase
    hex) and the R6 ``sha256:<hex>`` receipts.  Conversion happens here, once, so
    downstream identity always stores one explicit form.  Anything else — wrong
    length, uppercase, unknown prefix, whitespace, or a digest with a truncated
    hex tail — is refused instead of being coerced.
    """

    if not isinstance(value, str):
        raise ValueError(f"{name} must be a lowercase SHA-256 string")
    if RAW_SHA256_PATTERN.match(value):
        return "sha256:" + value
    if value.startswith("sha256:") and RAW_SHA256_PATTERN.match(value[7:]):
        return value
    raise ValueError(
        f"{name} must be 64 lowercase hex or sha256:<64 lowercase hex>"
    )

#: Contract name for topology (atomic numbers + bonds) identity.
TOPOLOGY_DIGEST_CONTRACT = "topology-digest/1.0.0"

#: Contract name for the binary encoding introduced with R6-4 REV2.
COORDINATE_DIGEST_CONTRACT = "coordinate-digest/1.0.0"

#: Receipt contracts whose coordinate digests are the legacy JSON text encoding.
LEGACY_JSON_COORDINATE_CONTRACTS: frozenset[str] = frozenset(
    {
        "joint-hydrogen-relaxation/1.0.0",
        "joint-hydrogen-relaxation/1.1.0",
    }
)


def _rows(coordinates: torch.Tensor) -> list[list[float]]:
    tensor = coordinates.detach()
    if tensor.ndim != 2 or tensor.shape[1] != 3:
        raise ValueError("coordinates must be a sequence of (x, y, z) triples")
    return [[float(value) for value in row] for row in tensor.tolist()]


def canonical_coordinate_sha256(coordinates: torch.Tensor) -> str:
    """Digest of ``float64``, C-contiguous, little-endian ``(N, 3)`` coordinates.

    Atom order is the caller's order and is part of the digest; the array is neither
    sorted nor re-oriented.  Shape is implicit in the byte count, so a ``(N, 3)`` array
    and any reshape with the same values have the same digest only if the flat layout
    matches — callers must pass the natural ``(atoms, 3)`` layout.
    """

    array = coordinates.detach().to(dtype=torch.float64, device="cpu").contiguous().numpy()
    payload = array.astype("<f8", copy=False).tobytes(order="C")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def legacy_json_coordinate_sha256(coordinates: torch.Tensor) -> str:
    """Digest used by the 1.0.0/1.1.0 joint relaxation receipts (do not change)."""

    payload = json.dumps(_rows(coordinates), separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def coordinate_digest_contract_for(contract: str) -> str:
    """Name the digest encoding implied by a receipt contract."""

    if contract in LEGACY_JSON_COORDINATE_CONTRACTS:
        return "legacy-json/1.0.0"
    return COORDINATE_DIGEST_CONTRACT


def coordinate_sha256_for_contract(
    coordinates: Sequence[Sequence[float]] | torch.Tensor, contract: str
) -> str:
    """Compute the digest a receipt with ``contract`` recorded for these coordinates."""

    tensor = coordinates.detach() if isinstance(coordinates, torch.Tensor) else torch.as_tensor(
        coordinates, dtype=torch.float64
    )
    if contract in LEGACY_JSON_COORDINATE_CONTRACTS:
        return legacy_json_coordinate_sha256(tensor)
    return canonical_coordinate_sha256(tensor)


def canonical_topology_sha256(
    atomic_numbers: Sequence[int], bonds: Sequence[Sequence[int]]
) -> str:
    """Digest the ligand/receptor topology that a successor is bound to.

    Atomic numbers keep their caller order (the atom mapping); bonds are canonicalised as
    sorted, de-duplicated index pairs so equivalent bond lists hash the same.  An empty
    bond list still yields a valid digest and records that no bonds were supplied.
    """

    numbers = [int(number) for number in atomic_numbers]
    pairs = sorted({(int(a), int(b)) if int(a) <= int(b) else (int(b), int(a)) for a, b in bonds})
    payload = json.dumps(
        {"atomic_numbers": numbers, "bonds": [list(pair) for pair in pairs]},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()
