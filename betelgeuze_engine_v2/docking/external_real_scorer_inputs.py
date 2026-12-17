"""Wave 4 real-scorer input preparation contract (no scorer execution).

This module prepares the exact per-target and per-candidate inputs a real
ChemistryPoseScorerV1 call would need.  It never imports, instantiates, or
invokes the scorer.  Native extension identity is bound with static file pins
(path + SHA-256) that are verified by reading bytes, not by importing the
extension.  The shared target context is acquired exclusively through
``external_target_context_contract.py`` and candidates are validated through
``external_pose_adapter.adapt_external_pose`` so no scoring or validation logic
is duplicated here.

An input record built here is not an approval.  The real scorer call entry
points remain blocked; no approval-gated execution path is enabled by this
module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from .external_pose_adapter import (
    ExternalPoseAdapterError,
    ExternalPoseInput,
    ExternalProposal,
    adapt_external_pose,
)
from .external_scorer_connector import (
    CandidateScorerBinding,
    REAL_SCORER_MODULE,
    REAL_SCORER_QUALNAME,
    create_candidate_scorer_binding,
    verify_connector_backend_identity,
)
from .external_scoring_context import (
    ExternalScoringContext,
    SharedExternalScoringContextRegistry,
)
from .external_target_context_contract import (
    TargetContextBuildResult,
    TargetContextInputs,
    assert_context_matches_inputs,
    build_shared_target_context,
)


REAL_SCORER_INPUT_CONTRACT = "r7-sf-external-real-scorer-input/1.0.0"
PREPARED_TARGET_INPUT_CONTRACT = (
    "r7-sf-external-prepared-target-scoring-inputs/1.0.0"
)
PREPARED_CANDIDATE_INPUT_CONTRACT = (
    "r7-sf-external-prepared-candidate-scoring-input/1.0.0"
)
SCORER_IDENTITY_PIN_CONTRACT = "r7-sf-external-scorer-identity-pin/1.0.0"
NATIVE_EXTENSION_PIN_CONTRACT = "r7-sf-external-native-extension-pin/1.0.0"
BACKEND_RECEIPT_BINDING_CONTRACT = (
    "r7-sf-external-scorer-backend-receipt-binding/1.0.0"
)

# Mirrors the schema id hashed by scorer_v1.ScorerBackendReceipt._projection.
# The literal is intentionally duplicated so this module never imports scorer_v1.
SCORER_V1_BACKEND_RECEIPT_SCHEMA_ID = (
    "betelgeuze.engine_v2_scorer_v1_backend_receipt/1.0.0"
)
RUST_CPU_BACKEND = "rust_cpu_required"
NATIVE_EXTENSION_MODULE = "betelgeuze_engine_v2_native"

INPUT_INVALID = "REAL_SCORER_INPUT_INVALID"
PIN_INVALID = "REAL_SCORER_INPUT_PIN_INVALID"
NATIVE_IDENTITY_UNAVAILABLE = "REAL_SCORER_NATIVE_IDENTITY_UNAVAILABLE"
NATIVE_IDENTITY_MISMATCH = "REAL_SCORER_NATIVE_IDENTITY_MISMATCH"
SCORER_SOURCE_MISMATCH = "REAL_SCORER_SOURCE_MISMATCH"
SCORER_IDENTITY_MISMATCH = "REAL_SCORER_IDENTITY_MISMATCH"
SCORER_CONFIG_MISMATCH = "REAL_SCORER_CONFIG_MISMATCH"
SCORER_BACKEND_MISMATCH = "REAL_SCORER_BACKEND_MISMATCH"
SCORER_BACKEND_UNSUPPORTED = "REAL_SCORER_BACKEND_UNSUPPORTED"

_SHA256_LEN = 64


class RealScorerInputError(ValueError):
    """One real-scorer input preparation invariant failed closed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == _SHA256_LEN
        and all(character in "0123456789abcdef" for character in value)
        and value != "0" * _SHA256_LEN
    )


def _require_sha256(value: object, *, name: str) -> str:
    if not _is_sha256(value):
        raise RealScorerInputError(
            INPUT_INVALID,
            f"{name} must be a non-zero lowercase sha256 hex digest",
        )
    return str(value)


def _require_token(value: object, *, name: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or any(character.isspace() for character in value)
    ):
        raise RealScorerInputError(
            INPUT_INVALID, f"{name} must be a non-empty token"
        )
    return value


def _require_text(value: object, *, name: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise RealScorerInputError(
            INPUT_INVALID, f"{name} must be a non-empty trimmed string"
        )
    return value


def _require_absolute_path(value: object, *, name: str) -> str:
    text = _require_text(value, name=name)
    if not Path(text).is_absolute():
        raise RealScorerInputError(
            INPUT_INVALID, f"{name} must be an absolute path"
        )
    return text


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_file_digest(
    path_text: str,
    expected_sha256: str,
    *,
    label: str,
    missing_code: str,
    mismatch_code: str,
) -> None:
    path = Path(path_text)
    if not path.is_file():
        raise RealScorerInputError(
            missing_code, f"{label} file is unavailable: {path_text}"
        )
    observed = _sha256_file(path)
    if observed != expected_sha256:
        raise RealScorerInputError(
            mismatch_code,
            f"{label} identity changed: expected {expected_sha256}, "
            f"observed {observed}",
        )


def _validate_build_flags(value: object) -> tuple[str, ...]:
    if not isinstance(value, (tuple, list)):
        raise RealScorerInputError(
            INPUT_INVALID, "build_flags must be a sequence"
        )
    flags: list[str] = []
    for flag in value:
        text = _require_token(flag, name="build_flag")
        flags.append(text)
    if len(set(flags)) != len(flags):
        raise RealScorerInputError(
            INPUT_INVALID, "build_flags must be unique"
        )
    return tuple(flags)


@dataclass(frozen=True)
class NativeExtensionIdentityPin:
    """Static file identity pin for the native scorer extension.

    Verification opens the file and hashes its bytes; it never calls
    ``importlib`` or any attribute of the native module.
    """

    extension_module: str
    extension_path: str
    extension_sha256: str
    cargo_lock_path: str
    cargo_lock_sha256: str
    backend: str
    backend_version: str
    rustc_version: str
    target_triple: str
    build_flags: tuple[str, ...] = ()
    contract: str = NATIVE_EXTENSION_PIN_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != NATIVE_EXTENSION_PIN_CONTRACT:
            raise RealScorerInputError(
                PIN_INVALID, "native extension pin contract is unknown"
            )
        _require_token(self.extension_module, name="extension_module")
        if self.extension_module != NATIVE_EXTENSION_MODULE:
            raise RealScorerInputError(
                NATIVE_IDENTITY_MISMATCH,
                "native extension module is not the reviewed scorer extension",
            )
        _require_absolute_path(self.extension_path, name="extension_path")
        if not self.extension_path.endswith(".so"):
            raise RealScorerInputError(
                NATIVE_IDENTITY_MISMATCH,
                "native extension path must be a shared object (.so)",
            )
        _require_sha256(self.extension_sha256, name="extension_sha256")
        _require_absolute_path(self.cargo_lock_path, name="cargo_lock_path")
        _require_sha256(self.cargo_lock_sha256, name="cargo_lock_sha256")
        if self.backend != RUST_CPU_BACKEND:
            raise RealScorerInputError(
                SCORER_BACKEND_UNSUPPORTED,
                "only the required native Rust CPU backend is bound",
            )
        _require_token(self.backend_version, name="backend_version")
        _require_text(self.rustc_version, name="rustc_version")
        _require_token(self.target_triple, name="target_triple")
        object.__setattr__(
            self, "build_flags", _validate_build_flags(self.build_flags)
        )

    @classmethod
    def from_files(
        cls,
        *,
        extension_path: str | Path,
        cargo_lock_path: str | Path,
        backend_version: str,
        rustc_version: str,
        target_triple: str,
        build_flags: tuple[str, ...] | list[str] = (),
        extension_module: str = NATIVE_EXTENSION_MODULE,
        backend: str = RUST_CPU_BACKEND,
    ) -> "NativeExtensionIdentityPin":
        """Hash real files and build a static pin without importing them."""

        extension = Path(extension_path).resolve()
        cargo = Path(cargo_lock_path).resolve()
        if not extension.is_file():
            raise RealScorerInputError(
                NATIVE_IDENTITY_UNAVAILABLE,
                f"native extension file is unavailable: {extension}",
            )
        if not cargo.is_file():
            raise RealScorerInputError(
                NATIVE_IDENTITY_UNAVAILABLE,
                f"Cargo.lock file is unavailable: {cargo}",
            )
        pin = cls(
            extension_module=extension_module,
            extension_path=str(extension),
            extension_sha256=_sha256_file(extension),
            cargo_lock_path=str(cargo),
            cargo_lock_sha256=_sha256_file(cargo),
            backend=backend,
            backend_version=backend_version,
            rustc_version=rustc_version,
            target_triple=target_triple,
            build_flags=tuple(build_flags),
        )
        return pin.verify()

    def payload(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "extension_module": self.extension_module,
            "extension_path": self.extension_path,
            "extension_sha256": self.extension_sha256,
            "cargo_lock_path": self.cargo_lock_path,
            "cargo_lock_sha256": self.cargo_lock_sha256,
            "backend": self.backend,
            "backend_version": self.backend_version,
            "rustc_version": self.rustc_version,
            "target_triple": self.target_triple,
            "build_flags": list(self.build_flags),
        }

    @property
    def identity_sha256(self) -> str:
        return _digest(self.payload())

    def to_dict(self) -> dict[str, Any]:
        payload = self.payload()
        payload["identity_sha256"] = self.identity_sha256
        return payload

    def verify(self) -> "NativeExtensionIdentityPin":
        _verify_file_digest(
            self.extension_path,
            self.extension_sha256,
            label="native extension",
            missing_code=NATIVE_IDENTITY_UNAVAILABLE,
            mismatch_code=NATIVE_IDENTITY_MISMATCH,
        )
        _verify_file_digest(
            self.cargo_lock_path,
            self.cargo_lock_sha256,
            label="Cargo.lock",
            missing_code=NATIVE_IDENTITY_UNAVAILABLE,
            mismatch_code=NATIVE_IDENTITY_MISMATCH,
        )
        return self


def load_native_extension_pin(path: str | Path) -> NativeExtensionIdentityPin:
    """Read a static pin artifact and verify its file identities."""

    pin_path = Path(path)
    try:
        payload = json.loads(pin_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RealScorerInputError(
            PIN_INVALID, f"native extension pin artifact unreadable: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise RealScorerInputError(
            PIN_INVALID, "native extension pin artifact must be a JSON object"
        )
    required = {
        "extension_module",
        "extension_path",
        "extension_sha256",
        "cargo_lock_path",
        "cargo_lock_sha256",
        "backend",
        "backend_version",
        "rustc_version",
        "target_triple",
        "build_flags",
    }
    missing = required - set(payload)
    if missing:
        raise RealScorerInputError(
            PIN_INVALID,
            f"native extension pin artifact is missing fields: {sorted(missing)}",
        )
    if payload.get("contract") != NATIVE_EXTENSION_PIN_CONTRACT:
        raise RealScorerInputError(
            PIN_INVALID, "native extension pin contract is unknown"
        )
    pin = NativeExtensionIdentityPin(
        extension_module=payload["extension_module"],
        extension_path=payload["extension_path"],
        extension_sha256=payload["extension_sha256"],
        cargo_lock_path=payload["cargo_lock_path"],
        cargo_lock_sha256=payload["cargo_lock_sha256"],
        backend=payload["backend"],
        backend_version=payload["backend_version"],
        rustc_version=payload["rustc_version"],
        target_triple=payload["target_triple"],
        build_flags=tuple(payload["build_flags"]),
    )
    if "identity_sha256" in payload and payload["identity_sha256"] != (
        pin.identity_sha256
    ):
        raise RealScorerInputError(
            PIN_INVALID, "native extension pin identity digest does not match"
        )
    return pin.verify()


@dataclass(frozen=True)
class ScorerBackendReceiptBinding:
    """Static binding of the real scorer backend receipt.

    ``receipt_sha256`` reproduces the canonical receipt projection used by
    scorer_v1.ScorerBackendReceipt so it can be supplied to the connector's
    ``backend_receipt_sha256`` field later.  The receipt is supplied by a static
    artifact here; it is not obtained by instantiating the scorer.
    """

    backend: str
    backend_version: str
    implementation_source_sha256: str
    options_fingerprint_sha256: str
    extension_sha256: str
    cargo_lock_sha256: str
    rustc_version: str
    target_triple: str
    build_flags: tuple[str, ...] = ()
    implicit_fallback_allowed: bool = False
    contract: str = BACKEND_RECEIPT_BINDING_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != BACKEND_RECEIPT_BINDING_CONTRACT:
            raise RealScorerInputError(
                PIN_INVALID, "backend receipt binding contract is unknown"
            )
        if self.backend != RUST_CPU_BACKEND:
            raise RealScorerInputError(
                SCORER_BACKEND_UNSUPPORTED,
                "only the required native Rust CPU backend is bound",
            )
        _require_token(self.backend_version, name="backend_version")
        for name in (
            "implementation_source_sha256",
            "options_fingerprint_sha256",
            "extension_sha256",
            "cargo_lock_sha256",
        ):
            _require_sha256(getattr(self, name), name=name)
        _require_text(self.rustc_version, name="rustc_version")
        _require_token(self.target_triple, name="target_triple")
        object.__setattr__(
            self, "build_flags", _validate_build_flags(self.build_flags)
        )
        if self.implicit_fallback_allowed is not False:
            raise RealScorerInputError(
                SCORER_BACKEND_MISMATCH,
                "implicit fallback is not allowed for the real scorer",
            )

    def _projection(self) -> dict[str, Any]:
        return {
            "schema_id": SCORER_V1_BACKEND_RECEIPT_SCHEMA_ID,
            "backend": self.backend,
            "backend_version": self.backend_version,
            "implementation_source_sha256": self.implementation_source_sha256,
            "options_fingerprint_sha256": self.options_fingerprint_sha256,
            "extension_sha256": self.extension_sha256,
            "cargo_lock_sha256": self.cargo_lock_sha256,
            "rustc_version": self.rustc_version,
            "target_triple": self.target_triple,
            "build_flags": list(self.build_flags),
            "implicit_fallback_allowed": False,
        }

    @property
    def receipt_sha256(self) -> str:
        return _digest(self._projection())

    @property
    def identity_sha256(self) -> str:
        return _digest(
            {
                "contract": self.contract,
                "receipt": self._projection(),
            }
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            **self._projection(),
            "receipt_sha256": self.receipt_sha256,
            "identity_sha256": self.identity_sha256,
        }

    @classmethod
    def from_native_pin(
        cls,
        pin: NativeExtensionIdentityPin,
        *,
        implementation_source_sha256: str,
        options_fingerprint_sha256: str,
    ) -> "ScorerBackendReceiptBinding":
        if not isinstance(pin, NativeExtensionIdentityPin):
            raise TypeError("pin must be NativeExtensionIdentityPin")
        return cls(
            backend=pin.backend,
            backend_version=pin.backend_version,
            implementation_source_sha256=implementation_source_sha256,
            options_fingerprint_sha256=options_fingerprint_sha256,
            extension_sha256=pin.extension_sha256,
            cargo_lock_sha256=pin.cargo_lock_sha256,
            rustc_version=pin.rustc_version,
            target_triple=pin.target_triple,
            build_flags=pin.build_flags,
        )

    def verify_against_native(
        self, pin: NativeExtensionIdentityPin
    ) -> "ScorerBackendReceiptBinding":
        if not isinstance(pin, NativeExtensionIdentityPin):
            raise TypeError("pin must be NativeExtensionIdentityPin")
        for name, observed, expected in (
            ("backend", self.backend, pin.backend),
            ("backend_version", self.backend_version, pin.backend_version),
            ("extension_sha256", self.extension_sha256, pin.extension_sha256),
            ("cargo_lock_sha256", self.cargo_lock_sha256, pin.cargo_lock_sha256),
            ("rustc_version", self.rustc_version, pin.rustc_version),
            ("target_triple", self.target_triple, pin.target_triple),
            ("build_flags", self.build_flags, pin.build_flags),
        ):
            if observed != expected:
                raise RealScorerInputError(
                    SCORER_BACKEND_MISMATCH,
                    f"backend receipt {name} does not match the native pin",
                )
        return self


@dataclass(frozen=True)
class ScorerIdentityPin:
    """Static identity pin for ChemistryPoseScorerV1 and its native backend."""

    scorer_id: str
    scorer_version: str
    scorer_module: str
    scorer_qualname: str
    scorer_source_path: str
    implementation_source_sha256: str
    scorer_config_sha256: str
    scorer_context_fingerprint_sha256: str
    backend_id: str
    native_extension: NativeExtensionIdentityPin
    backend_receipt: ScorerBackendReceiptBinding
    contract: str = SCORER_IDENTITY_PIN_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != SCORER_IDENTITY_PIN_CONTRACT:
            raise RealScorerInputError(
                PIN_INVALID, "scorer identity pin contract is unknown"
            )
        _require_token(self.scorer_id, name="scorer_id")
        _require_token(self.scorer_version, name="scorer_version")
        if (self.scorer_module, self.scorer_qualname) != (
            REAL_SCORER_MODULE,
            REAL_SCORER_QUALNAME,
        ):
            raise RealScorerInputError(
                SCORER_IDENTITY_MISMATCH,
                "scorer module/qualname is not the reviewed "
                "ChemistryPoseScorerV1 target",
            )
        _require_absolute_path(
            self.scorer_source_path, name="scorer_source_path"
        )
        if not self.scorer_source_path.endswith(".py"):
            raise RealScorerInputError(
                SCORER_IDENTITY_MISMATCH,
                "scorer source path must be a Python source file",
            )
        _require_sha256(
            self.implementation_source_sha256,
            name="implementation_source_sha256",
        )
        _require_sha256(self.scorer_config_sha256, name="scorer_config_sha256")
        _require_sha256(
            self.scorer_context_fingerprint_sha256,
            name="scorer_context_fingerprint_sha256",
        )
        _require_token(self.backend_id, name="backend_id")
        if not isinstance(
            self.native_extension, NativeExtensionIdentityPin
        ):
            raise RealScorerInputError(
                PIN_INVALID,
                "native_extension must be NativeExtensionIdentityPin",
            )
        if not isinstance(self.backend_receipt, ScorerBackendReceiptBinding):
            raise RealScorerInputError(
                PIN_INVALID,
                "backend_receipt must be ScorerBackendReceiptBinding",
            )

    def payload(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "scorer_id": self.scorer_id,
            "scorer_version": self.scorer_version,
            "scorer_module": self.scorer_module,
            "scorer_qualname": self.scorer_qualname,
            "scorer_source_path": self.scorer_source_path,
            "implementation_source_sha256": self.implementation_source_sha256,
            "scorer_config_sha256": self.scorer_config_sha256,
            "scorer_context_fingerprint_sha256": (
                self.scorer_context_fingerprint_sha256
            ),
            "backend_id": self.backend_id,
            "native_extension": self.native_extension.to_dict(),
            "backend_receipt": self.backend_receipt.to_dict(),
        }

    @property
    def identity_sha256(self) -> str:
        return _digest(self.payload())

    def to_dict(self) -> dict[str, Any]:
        payload = self.payload()
        payload["identity_sha256"] = self.identity_sha256
        return payload

    def verify(self) -> "ScorerIdentityPin":
        self.native_extension.verify()
        _verify_file_digest(
            self.scorer_source_path,
            self.implementation_source_sha256,
            label="scorer source",
            missing_code=NATIVE_IDENTITY_UNAVAILABLE,
            mismatch_code=SCORER_SOURCE_MISMATCH,
        )
        self.backend_receipt.verify_against_native(self.native_extension)
        if (
            self.backend_receipt.implementation_source_sha256
            != self.implementation_source_sha256
        ):
            raise RealScorerInputError(
                SCORER_SOURCE_MISMATCH,
                "backend receipt implementation source does not match "
                "the scorer source pin",
            )
        return self


def verify_scorer_identity_pin(
    pin: ScorerIdentityPin,
    *,
    context: ExternalScoringContext | None = None,
) -> ScorerIdentityPin:
    """Verify static file pins and bind them to a shared target context."""

    if not isinstance(pin, ScorerIdentityPin):
        raise TypeError("pin must be ScorerIdentityPin")
    pin.verify()
    if context is not None:
        if not isinstance(context, ExternalScoringContext):
            raise TypeError("context must be ExternalScoringContext")
        if (pin.scorer_id, pin.scorer_version) != (
            context.scorer_id,
            context.scorer_version,
        ):
            raise RealScorerInputError(
                SCORER_IDENTITY_MISMATCH,
                "scorer identity pin does not match the shared context",
            )
        if pin.scorer_config_sha256 != context.scorer_config_sha256:
            raise RealScorerInputError(
                SCORER_CONFIG_MISMATCH,
                "scorer config pin does not match the shared context",
            )
    return pin


@dataclass(frozen=True)
class PreparedTargetScoringInputs:
    """Common per-target inputs for every candidate and score kind."""

    target_id: str
    context: ExternalScoringContext
    context_build: TargetContextBuildResult
    scorer_pin: ScorerIdentityPin
    scorer_binding: CandidateScorerBinding
    context_inputs_sha256: str | None
    contract: str = PREPARED_TARGET_INPUT_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != PREPARED_TARGET_INPUT_CONTRACT:
            raise RealScorerInputError(
                PIN_INVALID, "prepared target input contract is unknown"
            )
        _require_token(self.target_id, name="target_id")
        if not isinstance(self.context, ExternalScoringContext):
            raise RealScorerInputError(
                INPUT_INVALID, "context must be ExternalScoringContext"
            )
        if not isinstance(self.context_build, TargetContextBuildResult):
            raise RealScorerInputError(
                INPUT_INVALID,
                "context_build must be TargetContextBuildResult",
            )
        if self.context_build.context.fingerprint_sha256 != (
            self.context.fingerprint_sha256
        ):
            raise RealScorerInputError(
                INPUT_INVALID,
                "context build result does not describe the prepared context",
            )
        if self.target_id != self.context.target_id:
            raise RealScorerInputError(
                INPUT_INVALID,
                "prepared target id does not match the shared context",
            )
        if not isinstance(self.scorer_pin, ScorerIdentityPin):
            raise RealScorerInputError(
                INPUT_INVALID, "scorer_pin must be ScorerIdentityPin"
            )
        if not isinstance(self.scorer_binding, CandidateScorerBinding):
            raise RealScorerInputError(
                INPUT_INVALID,
                "scorer_binding must be CandidateScorerBinding",
            )
        if self.scorer_binding.shared_context_fingerprint_sha256 != (
            self.context.fingerprint_sha256
        ):
            raise RealScorerInputError(
                INPUT_INVALID,
                "scorer binding was not created for this shared context",
            )
        if self.context_inputs_sha256 is not None:
            _require_sha256(
                self.context_inputs_sha256, name="context_inputs_sha256"
            )

    @property
    def scorer_binding_sha256(self) -> str:
        return _digest(self.scorer_binding.to_dict())

    def shared_identity_payload(self) -> dict[str, Any]:
        context = self.context
        return {
            "target_id": self.target_id,
            "receptor_system_sha256": context.receptor_system_sha256,
            "receptor_atom_count": context.receptor_atom_count,
            "pocket_definition_sha256": context.pocket_definition_sha256,
            "ligand_topology_sha256": context.ligand_topology.system_sha256,
            "ligand_partial_charges_sha256": (
                context.ligand_partial_charges_sha256
            ),
            "charge_model": context.charge_model,
            "reference_fingerprint_sha256": (
                context.reference.fingerprint_sha256
            ),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "context_fingerprint_sha256": self.context.fingerprint_sha256,
            "context_contract": self.context.contract,
            "target_context_inputs_sha256": self.context_inputs_sha256,
            "context_build": self.context_build.to_dict(),
            "shared_identity": self.shared_identity_payload(),
            "scorer_identity_pin_sha256": self.scorer_pin.identity_sha256,
            "scorer_binding": self.scorer_binding.to_dict(),
            "scorer_binding_sha256": self.scorer_binding_sha256,
        }

    @property
    def identity_sha256(self) -> str:
        return _digest(self.to_dict())


def prepare_target_scoring_inputs(
    target_id: str,
    *,
    loader: Callable[[str], TargetContextInputs],
    registry: SharedExternalScoringContextRegistry,
    scorer_pin: ScorerIdentityPin,
) -> PreparedTargetScoringInputs:
    """Acquire the one shared target context and bind the real scorer identity."""

    if not isinstance(scorer_pin, ScorerIdentityPin):
        raise TypeError("scorer_pin must be ScorerIdentityPin")
    if not isinstance(registry, SharedExternalScoringContextRegistry):
        raise TypeError(
            "registry must be SharedExternalScoringContextRegistry"
        )
    if not callable(loader):
        raise TypeError("loader must be callable")
    target_id = _require_token(target_id, name="target_id")

    captured: list[TargetContextInputs] = []

    def capturing_loader(requested: str) -> TargetContextInputs:
        inputs = loader(requested)
        captured.append(inputs)
        return inputs

    build = build_shared_target_context(
        target_id, loader=capturing_loader, registry=registry
    )
    context = build.context
    if captured:
        assert_context_matches_inputs(context, captured[0])
    verify_scorer_identity_pin(scorer_pin, context=context)

    binding = create_candidate_scorer_binding(
        context=context,
        backend_id=scorer_pin.backend_id,
        implementation_source_sha256=scorer_pin.implementation_source_sha256,
        backend=scorer_pin.backend_receipt.backend,
        backend_version=scorer_pin.backend_receipt.backend_version,
        backend_options_fingerprint_sha256=(
            scorer_pin.backend_receipt.options_fingerprint_sha256
        ),
        backend_receipt_sha256=scorer_pin.backend_receipt.receipt_sha256,
        scorer_context_fingerprint_sha256=(
            scorer_pin.scorer_context_fingerprint_sha256
        ),
    )
    verify_connector_backend_identity(
        binding, expected_backend_id=scorer_pin.backend_id
    )
    return PreparedTargetScoringInputs(
        target_id=target_id,
        context=context,
        context_build=build,
        scorer_pin=scorer_pin,
        scorer_binding=binding,
        context_inputs_sha256=build.inputs_sha256,
    )


@dataclass(frozen=True)
class PreparedCandidateScoringInput:
    """Independent original/successor candidate input (no score, no parent score)."""

    candidate_id: str
    target_id: str
    source_kind: str
    source_receipt_sha256: str | None
    candidate_identity_sha256: str
    topology_sha256: str
    topology_structure_sha256: str
    partial_charges_sha256: str
    reference_fingerprint_sha256: str
    coordinate_frame_id: str
    units: str
    atom_count: int
    atom_mapping: tuple[int, ...]
    mapping_sha256: str
    coordinate_evidence_sha256: str
    proposal_fingerprint_sha256: str
    context_fingerprint_sha256: str
    context_inputs_sha256: str | None
    scorer_binding_sha256: str
    proposal: ExternalProposal = field(repr=False, compare=False)
    contract: str = PREPARED_CANDIDATE_INPUT_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != PREPARED_CANDIDATE_INPUT_CONTRACT:
            raise RealScorerInputError(
                PIN_INVALID, "prepared candidate input contract is unknown"
            )
        for name in ("candidate_id", "target_id", "source_kind"):
            _require_token(getattr(self, name), name=name)
        if self.source_receipt_sha256 is not None:
            _require_sha256(
                self.source_receipt_sha256, name="source_receipt_sha256"
            )
        for name in (
            "candidate_identity_sha256",
            "topology_sha256",
            "topology_structure_sha256",
            "partial_charges_sha256",
            "reference_fingerprint_sha256",
            "mapping_sha256",
            "coordinate_evidence_sha256",
            "proposal_fingerprint_sha256",
            "context_fingerprint_sha256",
            "scorer_binding_sha256",
        ):
            _require_sha256(getattr(self, name), name=name)
        _require_token(self.coordinate_frame_id, name="coordinate_frame_id")
        if self.units != "angstrom":
            raise RealScorerInputError(
                INPUT_INVALID, "prepared input units must be angstrom"
            )
        if type(self.atom_count) is not int or self.atom_count <= 0:
            raise RealScorerInputError(
                INPUT_INVALID, "atom_count must be a positive integer"
            )
        if not isinstance(self.atom_mapping, tuple) or len(
            self.atom_mapping
        ) != self.atom_count:
            raise RealScorerInputError(
                INPUT_INVALID,
                "atom_mapping must cover every ligand atom",
            )
        if sorted(self.atom_mapping) != list(range(self.atom_count)):
            raise RealScorerInputError(
                INPUT_INVALID, "atom_mapping must be a bijection"
            )
        if not isinstance(self.proposal, ExternalProposal):
            raise RealScorerInputError(
                INPUT_INVALID, "proposal must be ExternalProposal"
            )
        if self.context_inputs_sha256 is not None:
            _require_sha256(
                self.context_inputs_sha256, name="context_inputs_sha256"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "candidate_id": self.candidate_id,
            "target_id": self.target_id,
            "source_kind": self.source_kind,
            "source_receipt_sha256": self.source_receipt_sha256,
            "candidate_identity_sha256": self.candidate_identity_sha256,
            "topology_sha256": self.topology_sha256,
            "topology_structure_sha256": self.topology_structure_sha256,
            "partial_charges_sha256": self.partial_charges_sha256,
            "reference_fingerprint_sha256": (
                self.reference_fingerprint_sha256
            ),
            "coordinate_frame_id": self.coordinate_frame_id,
            "units": self.units,
            "atom_count": self.atom_count,
            "atom_mapping": list(self.atom_mapping),
            "mapping_sha256": self.mapping_sha256,
            "coordinate_evidence_sha256": self.coordinate_evidence_sha256,
            "proposal_fingerprint_sha256": self.proposal_fingerprint_sha256,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "context_inputs_sha256": self.context_inputs_sha256,
            "scorer_binding_sha256": self.scorer_binding_sha256,
            # There is deliberately no score, score receipt, or parent score.
        }

    @property
    def identity_sha256(self) -> str:
        return _digest(self.to_dict())

    @property
    def independent_score_input(self) -> bool:
        return True


def prepare_candidate_scoring_input(
    candidate: ExternalPoseInput,
    prepared_target: PreparedTargetScoringInputs,
) -> PreparedCandidateScoringInput:
    """Verify topology/charge/mapping/reference and prepare one independent input."""

    if not isinstance(candidate, ExternalPoseInput):
        raise TypeError("candidate must be ExternalPoseInput")
    if not isinstance(prepared_target, PreparedTargetScoringInputs):
        raise TypeError(
            "prepared_target must be PreparedTargetScoringInputs"
        )
    context = prepared_target.context
    try:
        adapted = adapt_external_pose(candidate, context)
    except ExternalPoseAdapterError as exc:
        raise RealScorerInputError(
            INPUT_INVALID,
            f"candidate {candidate.candidate_id!r} failed input validation: "
            f"{exc.code}: {exc.message}",
        ) from exc

    source_receipt = candidate.source_receipt_sha256
    if candidate.source_kind == "ORIGINAL_POSE" and source_receipt is not None:
        raise RealScorerInputError(
            INPUT_INVALID,
            "an original pose cannot inherit a score-bearing search receipt",
        )
    return PreparedCandidateScoringInput(
        candidate_id=candidate.candidate_id,
        target_id=candidate.target_id,
        source_kind=candidate.source_kind,
        source_receipt_sha256=source_receipt,
        candidate_identity_sha256=candidate.candidate_identity_sha256,
        topology_sha256=candidate.topology_sha256,
        topology_structure_sha256=context.ligand_topology.structure_sha256,
        partial_charges_sha256=candidate.partial_charges_sha256,
        reference_fingerprint_sha256=(
            context.reference.fingerprint_sha256
        ),
        coordinate_frame_id=candidate.coordinate_frame_id,
        units=candidate.units,
        atom_count=candidate.atom_count,
        atom_mapping=adapted.atom_mapping,
        mapping_sha256=adapted.mapping_sha256,
        coordinate_evidence_sha256=adapted.coordinate_evidence_sha256,
        proposal_fingerprint_sha256=adapted.proposal_fingerprint_sha256,
        context_fingerprint_sha256=context.fingerprint_sha256,
        context_inputs_sha256=prepared_target.context_inputs_sha256,
        scorer_binding_sha256=prepared_target.scorer_binding_sha256,
        proposal=adapted,
    )


def prepare_candidate_scoring_inputs(
    candidates: tuple[ExternalPoseInput, ...] | list[ExternalPoseInput],
    prepared_target: PreparedTargetScoringInputs,
) -> tuple[PreparedCandidateScoringInput, ...]:
    """Prepare independent inputs for every candidate of one target."""

    if not isinstance(prepared_target, PreparedTargetScoringInputs):
        raise TypeError(
            "prepared_target must be PreparedTargetScoringInputs"
        )
    seen: set[str] = set()
    prepared: list[PreparedCandidateScoringInput] = []
    for candidate in candidates:
        if not isinstance(candidate, ExternalPoseInput):
            raise RealScorerInputError(
                INPUT_INVALID, "every candidate must be ExternalPoseInput"
            )
        if candidate.candidate_id in seen:
            raise RealScorerInputError(
                INPUT_INVALID,
                f"duplicate candidate id {candidate.candidate_id!r}",
            )
        seen.add(candidate.candidate_id)
        prepared.append(
            prepare_candidate_scoring_input(candidate, prepared_target)
        )
    return tuple(prepared)


__all__ = [
    "REAL_SCORER_INPUT_CONTRACT",
    "PREPARED_TARGET_INPUT_CONTRACT",
    "PREPARED_CANDIDATE_INPUT_CONTRACT",
    "SCORER_IDENTITY_PIN_CONTRACT",
    "NATIVE_EXTENSION_PIN_CONTRACT",
    "BACKEND_RECEIPT_BINDING_CONTRACT",
    "RUST_CPU_BACKEND",
    "NATIVE_EXTENSION_MODULE",
    "NATIVE_IDENTITY_UNAVAILABLE",
    "NATIVE_IDENTITY_MISMATCH",
    "SCORER_SOURCE_MISMATCH",
    "SCORER_IDENTITY_MISMATCH",
    "SCORER_CONFIG_MISMATCH",
    "SCORER_BACKEND_MISMATCH",
    "SCORER_BACKEND_UNSUPPORTED",
    "RealScorerInputError",
    "NativeExtensionIdentityPin",
    "ScorerBackendReceiptBinding",
    "ScorerIdentityPin",
    "load_native_extension_pin",
    "verify_scorer_identity_pin",
    "PreparedTargetScoringInputs",
    "PreparedCandidateScoringInput",
    "prepare_target_scoring_inputs",
    "prepare_candidate_scoring_input",
    "prepare_candidate_scoring_inputs",
]
