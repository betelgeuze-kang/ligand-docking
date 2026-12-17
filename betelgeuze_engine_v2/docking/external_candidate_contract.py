"""Contract for pre-posed external candidates (CASF) that never touch the engine search.

The sealed docking pipeline produces candidates through its own authenticated search and
requires a synthetic D0 admission.  CASF poses are a *different population*: they were
produced outside the engine, so they must never be given an engine search receipt.
This module defines the frozen provenance record and the static (non-deserializing)
byte inspection used before any loader is allowed to run.

Nothing here unpickles, imports RDKit, or scores anything: ``inspect_posed_pickle`` only
reads the first bytes and the digest.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import hashlib
import re

EXTERNAL_CANDIDATE_CONTRACT = "external-casf-posed-candidate/1.0.0"
SOURCE_KIND_CASF_POSED_PICKLE = "casf_posed_pickle"
_SUPPORTED_SOURCE_KINDS = frozenset({SOURCE_KIND_CASF_POSED_PICKLE})
_PICKLE_MAGIC = b"\x80\x04"
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_TARGET_RE = re.compile(r"[0-9][0-9a-z]{3}\Z")
_ROLE_NUMBERED = "numbered_candidate"
_ROLE_ALIAS = "ligand_alias"
_SUPPORTED_ROLES = frozenset({_ROLE_NUMBERED, _ROLE_ALIAS})


class ExternalCandidateContractError(ValueError):
    """An external candidate record violates the frozen input contract."""


def _require_sha256(value: object, *, name: str) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise ExternalCandidateContractError(f"{name} must be lowercase sha256 hex")
    return value


def _require_positive_int(value: object, *, name: str) -> int:
    if type(value) is not int or value <= 0:
        raise ExternalCandidateContractError(f"{name} must be a positive integer")
    return value


@dataclass(frozen=True)
class ExternalCandidateSource:
    """Provenance of one pre-posed candidate file, before any molecule is loaded."""

    target_id: str
    file_name: str
    sha256: str
    size_bytes: int
    header8_hex: str
    source_kind: str = SOURCE_KIND_CASF_POSED_PICKLE
    role: str = _ROLE_NUMBERED
    engine_search_receipt_sha256: str | None = None
    contract: str = EXTERNAL_CANDIDATE_CONTRACT

    def __post_init__(self) -> None:
        if not isinstance(self.target_id, str) or _TARGET_RE.fullmatch(self.target_id) is None:
            raise ExternalCandidateContractError("external target_id is not a pdb id")
        if (
            not isinstance(self.file_name, str)
            or not self.file_name
            or self.file_name != self.file_name.strip()
            or "/" in self.file_name
            or "\\" in self.file_name
        ):
            raise ExternalCandidateContractError("external file_name is not a bare file name")
        _require_sha256(self.sha256, name="external candidate sha256")
        if self.role not in _SUPPORTED_ROLES:
            raise ExternalCandidateContractError("external candidate role is not supported")
        expected_numbered = re.compile(
            re.escape(self.target_id) + r"_[0-9]+\Z"
        )
        if self.role == _ROLE_NUMBERED:
            if expected_numbered.fullmatch(self.file_name) is None:
                raise ExternalCandidateContractError(
                    "numbered candidate file does not belong to its target id"
                )
        elif self.file_name not in (self.target_id, self.target_id + "_ligand"):
            raise ExternalCandidateContractError(
                "ligand alias file does not belong to its target id"
            )
        _require_positive_int(self.size_bytes, name="external candidate size_bytes")
        if not isinstance(self.header8_hex, str) or len(self.header8_hex) != 16:
            raise ExternalCandidateContractError("external header8_hex must be 8 bytes hex")
        if any(character not in "0123456789abcdef" for character in self.header8_hex):
            raise ExternalCandidateContractError("external header8_hex must be lowercase hex")
        if self.source_kind not in _SUPPORTED_SOURCE_KINDS:
            raise ExternalCandidateContractError("external source_kind is not supported")
        if bytes.fromhex(self.header8_hex)[:2] != _PICKLE_MAGIC:
            raise ExternalCandidateContractError(
                "casf_posed_pickle files must carry the pickle protocol-4 magic"
            )
        if self.engine_search_receipt_sha256 is not None:
            raise ExternalCandidateContractError(
                "external candidates must not carry an engine search receipt"
            )
        if self.contract != EXTERNAL_CANDIDATE_CONTRACT:
            raise ExternalCandidateContractError("external candidate contract is unknown")


@dataclass(frozen=True)
class ExternalCandidateBatch:
    """A frozen batch of pre-posed candidates with explicit denominators."""

    target_id: str
    candidates: tuple[ExternalCandidateSource, ...]
    original_denominator: int
    contract: str = EXTERNAL_CANDIDATE_CONTRACT

    def __post_init__(self) -> None:
        if not isinstance(self.target_id, str) or _TARGET_RE.fullmatch(self.target_id) is None:
            raise ExternalCandidateContractError("batch target_id is not a pdb id")
        if not isinstance(self.candidates, tuple) or not self.candidates:
            raise ExternalCandidateContractError("batch must hold at least one candidate")
        if any(candidate.target_id != self.target_id for candidate in self.candidates):
            raise ExternalCandidateContractError("batch candidates cross target ids")
        if any(candidate.role != _ROLE_NUMBERED for candidate in self.candidates):
            raise ExternalCandidateContractError(
                "a candidate batch must contain only numbered candidates"
            )
        names = [candidate.file_name for candidate in self.candidates]
        if len(set(names)) != len(names):
            raise ExternalCandidateContractError("batch candidate file names are not unique")
        sha_groups = {}
        for candidate in self.candidates:
            sha_groups[candidate.sha256] = sha_groups.get(candidate.sha256, 0) + 1
        self_denominator = _require_positive_int(
            self.original_denominator, name="batch original_denominator"
        )
        if self_denominator != len(self.candidates):
            raise ExternalCandidateContractError(
                "batch original_denominator must equal the byte-level candidate count"
            )
        if self.contract != EXTERNAL_CANDIDATE_CONTRACT:
            raise ExternalCandidateContractError("external batch contract is unknown")
        object.__setattr__(self, "sha_groups", tuple(sha_groups.items()))

    @property
    def unique_sha_denominator(self) -> int:
        return len(self.sha_groups)

    @property
    def duplicate_groups(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        from collections import defaultdict

        groups: dict[str, list[str]] = defaultdict(list)
        for candidate in self.candidates:
            groups[candidate.sha256].append(candidate.file_name)
        return tuple(
            (sha, tuple(names)) for sha, names in sorted(groups.items()) if len(names) > 1
        )


def inspect_posed_pickle(path: str | Path) -> dict[str, object]:
    """Read a candidate's bytes statically and report magic, digest and size only."""

    data = Path(path).read_bytes()
    if len(data) < 2 or data[:2] != _PICKLE_MAGIC:
        raise ExternalCandidateContractError(
            "file is not a pickle protocol-4 posed candidate"
        )
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data),
        "header8_hex": data[:8].hex(),
    }


__all__ = [
    "EXTERNAL_CANDIDATE_CONTRACT",
    "SOURCE_KIND_CASF_POSED_PICKLE",
    "ExternalCandidateBatch",
    "ExternalCandidateContractError",
    "ExternalCandidateSource",
    "inspect_posed_pickle",
]
