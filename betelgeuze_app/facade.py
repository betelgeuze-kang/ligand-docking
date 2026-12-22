"""Read-only-by-default facade methods over product and Engine v2 surfaces."""

from __future__ import annotations

from inspect import signature
from pathlib import Path
from typing import Any, Sequence

from .capabilities import (
    DEFAULT_ROOT,
    FACADE_VERSION,
    PRODUCT_MATRIX_RELATIVE_PATH,
    build_capability_snapshot,
)
from .contracts import DOCTOR_SCHEMA_VERSION, FACADE_STATUS_SCHEMA_VERSION, FacadeError


_ENGINE_DISPATCH_READ_ONLY_COMMANDS = frozenset({"verify-result", "verify-bundle"})
_ENGINE_OUTPUT_OPTION = "--output"


def _has_option(arguments: Sequence[str], option: str) -> bool:
    """Return whether argv requests an option, including argparse abbreviations.

    The owning CLI parsers use argparse's default ``allow_abbrev=True``, so an
    unambiguous prefix such as ``--out`` can select ``--output``. Treat any
    such abbreviation as the option before deciding whether delegation is
    read-only.
    """
    for item in arguments:
        candidate = item.split("=", 1)[0]
        if candidate == option:
            return True
        if (
            option.startswith("--")
            and len(candidate) > 2
            and option.startswith(candidate)
        ):
            return True
    return False


def _deny_engine_command(
    mode: str,
    argv: Sequence[str],
    *,
    option: str | None = None,
) -> None:
    command = argv[0] if argv else ""
    details: dict[str, Any] = {
        "mode": mode,
        "command": command,
        "requires_opt_in": "allow_execution",
    }
    if option is not None:
        details["option"] = option
    suffix = f" with {option}" if option is not None else ""
    raise FacadeError(
        "read_only_violation",
        (
            f"read-only facade blocked {mode!r} engine command {command!r}{suffix}; "
            "pass allow_execution=True (CLI: --allow-execution) to delegate explicitly"
        ),
        category="permission_denied",
        details=details,
    )


def _check_engine_delegation(mode: str, argv: Sequence[str]) -> None:
    arguments = list(argv)
    if not arguments or arguments[0] in {"--help", "-h"}:
        return
    command = arguments[0]
    if mode == "dispatch" and command in _ENGINE_DISPATCH_READ_ONLY_COMMANDS:
        if _has_option(arguments[1:], _ENGINE_OUTPUT_OPTION):
            _deny_engine_command(mode, arguments, option=_ENGINE_OUTPUT_OPTION)
        return
    # Standalone commands all write an output artifact or execute docking.
    _deny_engine_command(mode, arguments)


class UnifiedFacade:
    """A thin, read-only-by-default facade.

    Capability discovery is static. Product pass-through reaches the product
    CLI's local status-artifact reads only. Engine v2 pass-through is
    deny-by-default: only read-only verification commands are delegated unless
    the caller explicitly passes ``allow_execution=True``. Delegated commands
    retain the owning CLI's argument parsing, validation, and fail-closed
    behavior.
    """

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root).resolve() if root is not None else DEFAULT_ROOT

    def capabilities(self) -> dict[str, Any]:
        return build_capability_snapshot(self.root)

    def status(self) -> dict[str, Any]:
        snapshot = self.capabilities()
        return {
            "schema_version": FACADE_STATUS_SCHEMA_VERSION,
            "facade_version": FACADE_VERSION,
            "snapshot_sha256": snapshot["snapshot_sha256"],
            "producers": snapshot["producers"],
            "capability_summary": snapshot["summary"],
            "policy": snapshot["policy"],
        }

    def doctor(self) -> dict[str, Any]:
        snapshot = self.capabilities()
        checks: list[dict[str, Any]] = []
        matrix_path = self.root / PRODUCT_MATRIX_RELATIVE_PATH

        checks.append(
            {
                "check": "product_capability_matrix_present",
                "status": "pass" if matrix_path.is_file() else "fail",
                "detail": PRODUCT_MATRIX_RELATIVE_PATH,
            }
        )
        product = snapshot["producers"]["product"]
        product_ok = (
            product.get("loaded") is True
            and product.get("verification_status") == "product_capability_matrix_verified"
        )
        checks.append(
            {
                "check": "product_capability_matrix_verified",
                "status": "pass" if product_ok else "fail",
                "detail": product.get("verification_status"),
            }
        )
        engine = snapshot["producers"]["engine_v2"]
        engine_loaded = engine.get("loaded") is True
        checks.append(
            {
                "check": "engine_v2_capability_producer",
                "status": "pass" if engine_loaded else "warn",
                "detail": engine.get("implementation_stage") or engine.get("error"),
            }
        )
        for producer_name, check_name in (
            ("product", "product_cli_import"),
            ("engine_v2", "engine_v2_cli_import"),
        ):
            if producer_name == "engine_v2" and not engine_loaded:
                checks.append(
                    {
                        "check": check_name,
                        "status": "warn",
                        "detail": "engine_v2 producer is not loaded",
                    }
                )
                continue
            try:
                if producer_name == "product":
                    __import__("betelgeuze_product.cli")
                else:
                    __import__("betelgeuze_engine_v2.cli_dispatch")
                checks.append({"check": check_name, "status": "pass", "detail": "imported"})
            except Exception as exc:  # noqa: BLE001
                checks.append(
                    {
                        "check": check_name,
                        "status": "fail",
                        "detail": f"{type(exc).__name__}: {exc}",
                    }
                )
        execution_locked = all(
            item.get("execution_enabled") is False
            and item.get("customer_execution_enabled") is False
            for item in snapshot["capabilities"]
        )
        checks.append(
            {
                "check": "capability_execution_locked",
                "status": "pass" if execution_locked else "fail",
                "detail": f"capabilities={snapshot['summary']['capability_count']}",
            }
        )
        policy = snapshot["policy"]
        policy_locked = (
            policy.get("read_only") is True
            and policy.get("execution_enabled") is False
            and policy.get("customer_execution_enabled") is False
        )
        checks.append(
            {
                "check": "facade_read_only_policy",
                "status": "pass" if policy_locked else "fail",
                "detail": "read_only=True execution_enabled=False customer_execution_enabled=False",
            }
        )
        default_allow_execution = signature(self.engine_main).parameters[
            "allow_execution"
        ].default
        checks.append(
            {
                "check": "engine_delegation_requires_opt_in",
                "status": "pass" if default_allow_execution is False else "fail",
                "detail": "default allow_execution=False",
            }
        )
        healthy = all(item["status"] != "fail" for item in checks)
        return {
            "schema_version": DOCTOR_SCHEMA_VERSION,
            "facade_version": FACADE_VERSION,
            "healthy": healthy,
            "snapshot_sha256": snapshot["snapshot_sha256"],
            "checks": checks,
        }

    def product_main(self, argv: Sequence[str] | None = None) -> int:
        """Pass arguments to the product CLI's status-artifact reader.

        The product CLI exposed here accepts only local status artifact reads;
        its separate docking composition is not imported or reachable through
        this facade method.
        """

        try:
            from betelgeuze_product.cli import main as product_main
        except Exception as exc:  # noqa: BLE001
            raise FacadeError(
                "product_cli_unavailable",
                f"unable to import product CLI: {type(exc).__name__}: {exc}",
                category="dependency_unavailable",
            ) from exc
        return int(product_main(list(argv or [])))

    def engine_main(
        self,
        argv: Sequence[str] | None = None,
        *,
        mode: str = "dispatch",
        allow_execution: bool = False,
    ) -> int:
        """Pass arguments to an existing Engine v2 CLI entrypoint.

        Without ``allow_execution=True``, only read-only dispatch verification
        commands are delegated. Write and execution commands, including
        standalone commands and dispatch commands with ``--output``, raise
        :class:`FacadeError` before the owning CLI is imported or called.
        Delegation still forwards arguments verbatim and never rewrites the
        owning CLI's validation.
        """

        if mode not in {"dispatch", "standalone"}:
            raise FacadeError(
                "invalid_engine_mode",
                f"unsupported engine mode: {mode!r}",
                category="invalid_request",
            )
        if allow_execution is not True:
            _check_engine_delegation(mode, list(argv or []))

        try:
            if mode == "dispatch":
                from betelgeuze_engine_v2.cli_dispatch import main as engine_main
            else:
                from betelgeuze_engine_v2.standalone_cli import main as engine_main
        except Exception as exc:  # noqa: BLE001
            raise FacadeError(
                "engine_cli_unavailable",
                f"unable to import Engine v2 CLI: {type(exc).__name__}: {exc}",
                category="dependency_unavailable",
            ) from exc
        return int(engine_main(list(argv or [])))
