"""Read-only facade methods over existing product and Engine v2 surfaces."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from .capabilities import (
    DEFAULT_ROOT,
    FACADE_VERSION,
    PRODUCT_MATRIX_RELATIVE_PATH,
    build_capability_snapshot,
)
from .contracts import DOCTOR_SCHEMA_VERSION, FACADE_STATUS_SCHEMA_VERSION, FacadeError


class UnifiedFacade:
    """A thin, read-only facade.

    Capability discovery is static; pass-through methods retain the owning
    CLI's argument parsing, validation, and fail-closed behavior.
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
        healthy = all(item["status"] != "fail" for item in checks)
        return {
            "schema_version": DOCTOR_SCHEMA_VERSION,
            "facade_version": FACADE_VERSION,
            "healthy": healthy,
            "snapshot_sha256": snapshot["snapshot_sha256"],
            "checks": checks,
        }

    def product_main(self, argv: Sequence[str] | None = None) -> int:
        """Pass arguments to the existing product CLI without rewriting them."""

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
    ) -> int:
        """Pass arguments to an existing Engine v2 CLI entrypoint."""

        try:
            if mode == "dispatch":
                from betelgeuze_engine_v2.cli_dispatch import main as engine_main
            elif mode == "standalone":
                from betelgeuze_engine_v2.standalone_cli import main as engine_main
            else:
                raise FacadeError(
                    "invalid_engine_mode",
                    f"unsupported engine mode: {mode!r}",
                    category="invalid_request",
                )
        except FacadeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise FacadeError(
                "engine_cli_unavailable",
                f"unable to import Engine v2 CLI: {type(exc).__name__}: {exc}",
                category="dependency_unavailable",
            ) from exc
        return int(engine_main(list(argv or [])))
