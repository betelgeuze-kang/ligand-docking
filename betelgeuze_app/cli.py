"""Command-line entry point for the read-only-by-default unified facade."""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import sys
from collections.abc import Mapping
from typing import Any, Sequence

from .contracts import FacadeError
from .engine_profiles import (
    CLAIM_SAFE,
    FLAGSHIP_PIPELINE_KWARGS,
    FLAGSHIP_PROFILE_ALIASES,
    LEGACY_PROFILE_ALIASES,
    PRODUCT_STATUS,
    RELEASE_LABEL,
)
from .facade import FACADE_VERSION, UnifiedFacade
from .packaging_manifest import packaging_manifest


_PASS_THROUGH_COMMANDS = frozenset({"product", "engine-v2", "engine-v2-standalone"})
_VIEWER_REQUIRED_ASSETS = (
    "viewer/index.html",
    "viewer/app.js",
    "viewer/commercial_bridge.js",
    "viewer/vendor/molstar/4.5.0/molstar.js",
    "viewer/vendor/manifest.json",
)
_PREPARE_ALIASES = {
    "receptor": "prepare-receptor",
    "ligands": "prepare-ligands",
    "pocket": "define-pocket",
    "prepare-receptor": "prepare-receptor",
    "prepare-ligands": "prepare-ligands",
    "define-pocket": "define-pocket",
}
_PREPARE_HELP = """usage: betelgeuze prepare {receptor|ligands|pocket} [OPTIONS]

Delegate prepared-input generation to the Engine v2 standalone CLI:
  receptor  -> betelgeuze-engine-v2-standalone prepare-receptor
  ligands   -> betelgeuze-engine-v2-standalone prepare-ligands
  pocket    -> betelgeuze-engine-v2-standalone define-pocket

Run `betelgeuze prepare <verb> --help` for the Engine v2 options.
"""


class _StrictArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that never accepts long-option abbreviations."""

    def __init__(self, *args, **kwargs):
        # argparse defaults allow_abbrev=True for both the root parser and
        # subparsers created through parser_class. Force it off consistently so
        # an abbreviation such as --allow cannot be mistaken for the explicit
        # --allow-execution opt-in.
        kwargs["allow_abbrev"] = False
        super().__init__(*args, **kwargs)


def _print_json(payload: Any) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2))
    sys.stdout.write("\n")


def _print_error(error: FacadeError) -> None:
    sys.stderr.write(json.dumps(error.to_dict(), ensure_ascii=False, sort_keys=True))
    sys.stderr.write("\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = _StrictArgumentParser(
        prog="betelgeuze",
        description=(
            f"Betelgeuze {RELEASE_LABEL} Public Beta CLI (claim_safe={CLAIM_SAFE}): "
            "diagnose the installation, prepare inputs, dock ligands, report "
            "results, or serve the product API. Research prototype only."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=(
            f"betelgeuze {RELEASE_LABEL} (Public Beta · claim_safe={CLAIM_SAFE}; "
            f"facade {FACADE_VERSION})"
        ),
    )
    parser.add_argument(
        "--allow-execution",
        action="store_true",
        help=(
            "explicitly permit Engine v2 write/execution delegation; "
            "default is read-only"
        ),
    )
    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
        parser_class=_StrictArgumentParser,
    )
    subparsers.add_parser("capabilities", help="print the unified capability snapshot")
    subparsers.add_parser("status", help="print the unified status summary")
    doctor = subparsers.add_parser("doctor", help="run read-only facade health checks")
    doctor.add_argument("--json", action="store_true", help="print machine-readable output")
    product = subparsers.add_parser(
        "product",
        help="delegate a read-only product status-artifact query",
        add_help=False,
    )
    product.add_argument("args", nargs=argparse.REMAINDER)
    engine = subparsers.add_parser(
        "engine-v2",
        help="delegate Engine v2 cli_dispatch (read-only unless --allow-execution)",
        add_help=False,
    )
    engine.add_argument("args", nargs=argparse.REMAINDER)
    standalone = subparsers.add_parser(
        "engine-v2-standalone",
        help=(
            "delegate the Engine v2 standalone CLI "
            "(requires --allow-execution; all commands write or execute)"
        ),
        add_help=False,
    )
    standalone.add_argument("args", nargs=argparse.REMAINDER)
    dock = subparsers.add_parser(
        "dock",
        help="run the end-to-end docking pipeline",
        add_help=False,
    )
    dock.add_argument("args", nargs=argparse.REMAINDER)
    prepare = subparsers.add_parser(
        "prepare",
        help="prepare receptor, ligand, or pocket inputs via Engine v2 standalone",
        add_help=False,
    )
    prepare.add_argument("args", nargs=argparse.REMAINDER)
    report = subparsers.add_parser(
        "report",
        help="build a report via the Engine v2 standalone CLI",
        add_help=False,
    )
    report.add_argument("args", nargs=argparse.REMAINDER)
    benchmark = subparsers.add_parser(
        "benchmark",
        help="run the redocking benchmark over *_complex.pdb cases",
        add_help=False,
    )
    benchmark.add_argument("args", nargs=argparse.REMAINDER)
    serve = subparsers.add_parser(
        "serve",
        help="serve the commercial product API and viewer",
    )
    serve.add_argument("--host", default="127.0.0.1", help="bind address")
    serve.add_argument("--port", type=int, default=8000, help="bind port")
    return parser


def _dock_parser() -> argparse.ArgumentParser:
    parser = _StrictArgumentParser(
        prog="betelgeuze dock",
        description=(
            f"Run the end-to-end v0.7.0-beta Public Beta docking pipeline "
            f"(claim_safe={CLAIM_SAFE}; default profile v2 + Rust ILS + R3.5-MC-B0)."
        ),
    )
    parser.add_argument(
        "--receptor", "--receptor-path", dest="receptor_path", required=True
    )
    parser.add_argument("--ligand", "--ligand-path", dest="ligand_path", required=True)
    parser.add_argument("--out-dir", "--output-dir", dest="out_dir", required=True)
    parser.add_argument("--pocket", default=None)
    parser.add_argument("--top-k", dest="top_k", type=int, default=5)
    parser.add_argument(
        "--refine", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument(
        "--conformers",
        dest="conformers",
        type=_conformers_int,
        default=8,
        help="maximum ligand conformers to evaluate (1-16, default: 8)",
    )
    parser.add_argument(
        "--preset",
        choices=("beta-r35", "beta-v0.5", "v2+ils+r35", "r35", "legacy-v1", "v1+halton", "v1"),
        default="beta-r35",
        help=(
            "engine preset (default: beta-r35 / beta-v0.5 = v2 + Rust ILS + R3.5-MC-B0; "
            "legacy-v1 keeps the historical v1/Halton zero-config path)"
        ),
    )
    parser.add_argument(
        "--scorer",
        "--scorer-version",
        dest="scorer_version",
        choices=("v1", "v2"),
        default=None,
    )
    parser.add_argument(
        "--search-engine",
        choices=("halton", "ils"),
        default=None,
    )
    parser.add_argument(
        "--rescorer",
        choices=("r35", "r3", "r2", "off"),
        default=None,
        help="rescorer selection (r35=flagship R3.5-MC-B0, off=disable)",
    )
    parser.add_argument("--ils-exhaustiveness", type=_positive_int, default=None)
    parser.add_argument("--ils-n-polish", type=_positive_int, default=None)
    parser.add_argument("--ils-thread-count", type=_positive_int, default=None)
    parser.add_argument("--ils-grid-spacing", type=float, default=None)
    parser.add_argument(
        "--clean-rcsb-receptor",
        dest="clean_rcsb_receptor",
        action="store_true",
        default=False,
        help=(
            "opt in to deterministic RCSB-style receptor cleaning "
            "(altloc=highest_occupancy, connectivity=record_unrepresented)"
        ),
    )
    parser.add_argument(
        "--receptor-altloc-policy",
        dest="receptor_altloc_policy",
        choices=("reject", "first", "highest_occupancy"),
        default=None,
        help="receptor altloc policy override (default: strict reject; cleaned: highest_occupancy)",
    )
    parser.add_argument(
        "--receptor-connectivity-policy",
        dest="receptor_connectivity_policy",
        choices=("reject_unrepresented", "record_unrepresented"),
        default=None,
        help=(
            "receptor LINK/SSBOND/_struct_conn policy override "
            "(default: strict reject_unrepresented; cleaned: record_unrepresented)"
        ),
    )
    parser.add_argument(
        "--guided-seeds",
        dest="guided_seeds",
        action="store_true",
        default=False,
        help=(
            "opt in to deterministic guided anchor seeds for the flagship Rust "
            "ILS search (default: off)"
        ),
    )
    parser.add_argument(
        "--post-relax",
        dest="post_relax",
        action="store_true",
        default=False,
        help=(
            "opt in to uncalibrated GBSA-proxy post-relaxation "
            "(not a calibrated binding free energy; default: off)"
        ),
    )
    return parser


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"must be a positive integer, got {value!r}"
        ) from exc
    if number < 1:
        raise argparse.ArgumentTypeError(
            f"must be a positive integer, got {value!r}"
        )
    return number


def _conformers_int(value: str) -> int:
    number = _positive_int(value)
    if number > 16:
        raise argparse.ArgumentTypeError(
            f"must be an integer between 1 and 16, got {value!r}"
        )
    return number


def _benchmark_parser() -> argparse.ArgumentParser:
    parser = _StrictArgumentParser(
        prog="betelgeuze benchmark",
        description=(
            "Run the redocking benchmark over *_complex.pdb cases and write "
            "benchmark_summary.json and benchmark_report.md."
        ),
    )
    parser.add_argument("--dataset-dir", required=True, help="benchmark dataset directory")
    parser.add_argument("--out-dir", required=True, help="benchmark output directory")
    parser.add_argument(
        "--max-cases",
        dest="max_cases",
        type=_positive_int,
        default=5,
        help="maximum number of cases to run (default: 5)",
    )
    parser.add_argument(
        "--top-k",
        dest="top_k",
        type=_positive_int,
        default=5,
        help="number of ranked poses per case (default: 5)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=7,
        help="deterministic anti-leakage perturbation seed (default: 7)",
    )
    parser.add_argument(
        "--no-refine",
        dest="refine",
        action="store_false",
        default=True,
        help="disable local rigid refinement in the docking pipeline",
    )
    parser.add_argument(
        "--conformers",
        dest="conformers",
        type=_conformers_int,
        default=8,
        help="maximum ligand conformers to evaluate per case (1-16, default: 8)",
    )
    return parser


def _supports_keyword(func: Any, keyword: str) -> bool:
    """Return whether ``func`` can accept ``keyword`` as a keyword argument."""

    try:
        parameters = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    for parameter in parameters.values():
        if parameter.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if parameter.name == keyword and parameter.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ):
            return True
    return False


def _load_optional_module(name: str) -> tuple[Any | None, str, str]:
    """Import an optional module safely, returning ``(module, detail, status)``."""

    try:
        spec = importlib.util.find_spec(name)
    except Exception as exc:  # noqa: BLE001 - e.g. sys.modules[name] is a fake module
        module = sys.modules.get(name)
        if module is not None:
            return module, "", "available"
        return None, f"{type(exc).__name__}: {exc}", "unavailable"
    if spec is None:
        return None, "module not found", "unavailable"
    try:
        return importlib.import_module(name), "", "available"
    except Exception as exc:  # noqa: BLE001 - capability probing must not fail doctor
        return None, f"import failed: {type(exc).__name__}: {exc}", "error"


def _rust_native_capability() -> dict[str, Any]:
    module_name = "betelgeuze_engine_v2_native"
    capability: dict[str, Any] = {
        "module": module_name,
        "available": False,
        "status": "unavailable",
        "detail": "",
        "backend": "",
        "version": "",
    }
    module, detail, status = _load_optional_module(module_name)
    if module is None:
        capability["status"] = status
        capability["detail"] = detail
        return capability
    capability["available"] = True
    capability["status"] = "available"
    build_info = getattr(module, "build_info", None)
    info: Any = None
    try:
        if callable(build_info):
            info = build_info()
        elif isinstance(build_info, Mapping):
            info = build_info
    except Exception as exc:  # noqa: BLE001 - optional native metadata
        capability["detail"] = f"build_info unavailable: {type(exc).__name__}: {exc}"
    if isinstance(info, Mapping):
        serializable = {
            str(key): value
            for key, value in info.items()
            if isinstance(value, (str, int, float, bool)) or value is None
        }
        capability["build_info"] = serializable
        capability["backend"] = str(
            serializable.get("backend_id")
            or serializable.get("backend")
            or ""
        )
        capability["version"] = str(
            serializable.get("backend_version")
            or serializable.get("version")
            or ""
        )
    if not capability["version"]:
        try:
            capability["version"] = str(getattr(module, "__version__", "") or "")
        except Exception:  # noqa: BLE001
            capability["version"] = ""
    return capability


def _rdkit_capability() -> dict[str, Any]:
    capability: dict[str, Any] = {
        "module": "rdkit",
        "available": False,
        "status": "unavailable",
        "detail": "",
        "version": "",
    }
    module, detail, status = _load_optional_module("rdkit")
    if module is None:
        capability["status"] = status
        capability["detail"] = detail
        return capability
    capability["available"] = True
    capability["status"] = "available"
    try:
        rd_base = importlib.import_module("rdkit.rdBase")
        capability["version"] = str(getattr(rd_base, "rdkitVersion", "") or "")
    except Exception as exc:  # noqa: BLE001 - version probe is optional
        capability["detail"] = f"version unavailable: {type(exc).__name__}: {exc}"
    return capability


def _slim_api_capability() -> dict[str, Any]:
    module_name = "api.commercial_app"
    capability: dict[str, Any] = {
        "module": module_name,
        "available": False,
        "status": "unavailable",
        "detail": "",
        "health_path": "/api/v1/health",
        "create_app_available": False,
        "routes": [],
    }
    module, detail, status = _load_optional_module(module_name)
    if module is None:
        capability["status"] = status
        capability["detail"] = detail
        return capability
    create_app = getattr(module, "create_app", None)
    capability["create_app_available"] = callable(create_app)
    capability["health_path"] = str(
        getattr(module, "HEALTH_PATH", "/api/v1/health")
        or "/api/v1/health"
    )
    app = getattr(module, "app", None)
    routes: list[str] = []
    for route in getattr(app, "routes", []) or []:
        path = getattr(route, "path", None)
        if isinstance(path, str) and path not in routes:
            routes.append(path)
    capability["routes"] = sorted(routes)
    if callable(create_app):
        capability["available"] = True
        capability["status"] = "available"
    else:
        capability["status"] = "incomplete"
        capability["detail"] = "create_app is not available"
    return capability


def _molstar_viewer_capability() -> dict[str, Any]:
    from .packaging_manifest import product_root

    root = product_root()
    manifest = packaging_manifest()
    assets = {
        relative: (root / relative).is_file()
        for relative in _VIEWER_REQUIRED_ASSETS
    }
    missing = [relative for relative, present in assets.items() if not present]
    ready = not missing
    return {
        "available": ready,
        "viewer_ready": ready,
        "status": "available" if ready else "incomplete",
        "detail": (
            "all required viewer assets present"
            if ready
            else f"missing viewer assets: {', '.join(missing)}"
        ),
        "root": str(root),
        "assets": assets,
        "missing_assets": missing,
        "packaging_complete": bool(manifest.get("complete")),
    }


def _fallback_runtime_features(detail: str) -> dict[str, Any]:
    claim_flags = {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    guided = {
        "available": False,
        "status": "unavailable",
        "module": "betelgeuze_engine_v2.docking.guided_anchors",
        "module_importable": False,
        "pipeline_keyword": False,
        "pipeline_parameter": False,
        "opt_in": True,
        "default_enabled": False,
        "detail": detail,
        **claim_flags,
    }
    post_relax = {
        "available": False,
        "status": "unavailable",
        "module": "betelgeuze_engine_v2.physics.gb_numpy",
        "module_importable": False,
        "pipeline_keyword": False,
        "pipeline_parameter": False,
        "proxy": "gbsa_proxy_uncalibrated",
        "uncalibrated": True,
        "binding_free_energy_claim": False,
        "opt_in": True,
        "default_enabled": False,
        "detail": detail,
        **claim_flags,
    }
    hip_batch = {
        "available": False,
        "status": "fail_closed",
        "module": "betelgeuze_engine_v2.docking.hip_affinity_provider",
        "module_importable": False,
        "backend_status": "fail_closed_stub",
        "fail_closed": True,
        "hip_batch_available": False,
        "provider_status": {},
        "opt_in": True,
        "default_enabled": False,
        "detail": f"{detail}; fail-closed; no CPU fallback",
        **claim_flags,
    }
    return {
        "guided_seeds": guided,
        "post_relax": post_relax,
        "hip_batch": hip_batch,
    }


def _runtime_feature_capabilities() -> dict[str, Any]:
    detail = "feature probe unavailable"
    try:
        from api import commercial_app
    except Exception as exc:  # noqa: BLE001 - doctor must stay available
        detail = f"feature probe import failed: {type(exc).__name__}: {exc}"
    else:
        probe = getattr(commercial_app, "_runtime_feature_capabilities", None)
        if callable(probe):
            try:
                features = probe()
            except Exception as exc:  # noqa: BLE001 - fail closed
                detail = f"feature probe failed: {type(exc).__name__}: {exc}"
            else:
                if isinstance(features, Mapping):
                    return dict(features)
                detail = "feature probe returned non-mapping data"
        else:
            detail = "feature probe helper missing"
    return _fallback_runtime_features(detail)


def _runtime_feature_booleans(features: Mapping[str, Any]) -> dict[str, bool]:
    result: dict[str, bool] = {}
    for name in ("guided_seeds", "post_relax", "hip_batch"):
        feature = features.get(name)
        result[name] = bool(
            isinstance(feature, Mapping) and feature.get("available") is True
        )
    return result


def runtime_capabilities(
    features: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Report safe readiness probes for the unified product components."""

    rust = _rust_native_capability()
    rdkit = _rdkit_capability()
    slim_api = _slim_api_capability()
    viewer = _molstar_viewer_capability()
    feature_payload = (
        dict(features)
        if isinstance(features, Mapping)
        else _runtime_feature_capabilities()
    )
    return {
        "rust_native_cpu": rust,
        "native_rust_cpu": dict(rust),
        "rdkit_conformer_engine": rdkit,
        "slim_api": slim_api,
        "molstar_viewer": viewer,
        "features": feature_payload,
        **_runtime_feature_booleans(feature_payload),
        "rust_native_cpu_available": bool(rust["available"]),
        "rdkit_available": bool(rdkit["available"]),
        "slim_api_available": bool(slim_api["available"]),
        "viewer_ready": bool(viewer["viewer_ready"]),
    }


def _parse_pocket(raw: str) -> dict[str, Any]:
    """Resolve --pocket from an existing JSON file or an inline JSON object."""
    from pathlib import Path

    candidate = Path(raw)
    if candidate.is_file():
        try:
            text = candidate.read_text(encoding="utf-8")
        except OSError as exc:
            raise FacadeError(
                "pocket_file_unreadable",
                f"unable to read pocket file {raw!r}: {exc}",
                category="invalid_request",
            ) from exc
        source = f"pocket file {raw!r}"
    elif candidate.exists():
        raise FacadeError(
            "pocket_file_unreadable",
            f"pocket path is not a regular file: {raw!r}",
            category="invalid_request",
        )
    elif raw.lstrip().startswith(("{", "[")) or not (
        "/" in raw or "\\" in raw or raw.lower().endswith(".json")
    ):
        text = raw
        source = "--pocket value"
    else:
        raise FacadeError(
            "pocket_file_not_found",
            f"pocket file not found: {raw!r}",
            category="invalid_request",
        )
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FacadeError(
            "pocket_invalid_json",
            f"invalid JSON in {source}: {exc}",
            category="invalid_request",
        ) from exc
    if not isinstance(payload, dict):
        raise FacadeError(
            "pocket_not_object",
            f"{source} must be a JSON object, got {type(payload).__name__}",
            category="invalid_request",
        )
    return payload


def _run_dock(argv: list[str]) -> int:
    if not argv:
        _dock_parser().print_help()
        return 2
    arguments = _dock_parser().parse_args(argv)
    try:
        from betelgeuze_app.docking_pipeline import run_docking_pipeline
    except ImportError as exc:
        raise FacadeError(
            "docking_pipeline_unavailable",
            f"unable to import betelgeuze_app.docking_pipeline: {exc}",
            category="dependency_unavailable",
        ) from exc
    from pathlib import Path

    pocket = _parse_pocket(arguments.pocket) if arguments.pocket is not None else None
    call_kwargs: dict[str, Any] = {
        "receptor_path": Path(arguments.receptor_path),
        "ligand_path": Path(arguments.ligand_path),
        "out_dir": Path(arguments.out_dir),
        "pocket": pocket,
        "top_k": arguments.top_k,
        "refine": arguments.refine,
    }
    if _supports_keyword(run_docking_pipeline, "max_conformers"):
        call_kwargs["max_conformers"] = arguments.conformers
    if _supports_keyword(run_docking_pipeline, "receptor_cleaning"):
        cleaning_enabled = bool(
            getattr(arguments, "clean_rcsb_receptor", False)
        )
        call_kwargs["receptor_cleaning"] = (
            "rcsb_opt_in" if cleaning_enabled else "strict"
        )
        call_kwargs["receptor_altloc_policy"] = (
            arguments.receptor_altloc_policy
            if arguments.receptor_altloc_policy is not None
            else ("highest_occupancy" if cleaning_enabled else "reject")
        )
        call_kwargs["receptor_connectivity_policy"] = (
            arguments.receptor_connectivity_policy
            if arguments.receptor_connectivity_policy is not None
            else (
                "record_unrepresented"
                if cleaning_enabled
                else "reject_unrepresented"
            )
        )
    if _supports_keyword(run_docking_pipeline, "guided_seeds"):
        call_kwargs["guided_seeds"] = bool(
            getattr(arguments, "guided_seeds", False)
        )
    if getattr(arguments, "post_relax", False):
        if not _supports_keyword(run_docking_pipeline, "post_relax"):
            raise FacadeError(
                "post_relax_unavailable",
                "docking pipeline does not support post_relax; fail closed",
                category="dependency_unavailable",
            )
        call_kwargs["post_relax"] = True
    engine_kwargs: dict[str, Any] = {}
    if (
        arguments.preset in FLAGSHIP_PROFILE_ALIASES
        or arguments.preset in {"beta-r35", "r35"}
    ):
        engine_kwargs.update(FLAGSHIP_PIPELINE_KWARGS)
    # legacy-v1 alias intentionally leaves engine_kwargs empty (pipeline defaults)
    if arguments.scorer_version is not None:
        engine_kwargs["scorer_version"] = arguments.scorer_version
    if arguments.search_engine is not None:
        engine_kwargs["search_engine"] = arguments.search_engine
    if arguments.rescorer is not None:
        rescorer = arguments.rescorer
        engine_kwargs["rescorer_r2_enabled"] = rescorer != "off"
        engine_kwargs["rescorer_r2_model"] = (
            None if rescorer == "off" else "default"
        )
        engine_kwargs["rescorer_r3_model"] = {
            "r35": "r35",
            "r3": "default",
            "r2": None,
            "off": None,
        }[rescorer]
    for name, value in (
        ("ils_exhaustiveness", arguments.ils_exhaustiveness),
        ("ils_n_polish", arguments.ils_n_polish),
        ("ils_thread_count", arguments.ils_thread_count),
        ("ils_grid_spacing", arguments.ils_grid_spacing),
    ):
        if value is not None:
            engine_kwargs[name] = value
    for name, value in engine_kwargs.items():
        if _supports_keyword(run_docking_pipeline, name):
            call_kwargs[name] = value
    result = run_docking_pipeline(
        **call_kwargs
    )
    sys.stdout.write(
        json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2, default=str)
    )
    sys.stdout.write("\n")
    return 0 if result.get("status") == "ok" else 1


def _run_benchmark(argv: list[str]) -> int:
    if not argv:
        _benchmark_parser().print_help()
        return 2
    arguments = _benchmark_parser().parse_args(argv)
    try:
        from betelgeuze_app.redocking_benchmark import run_redocking_benchmark
    except ImportError as exc:
        raise FacadeError(
            "redocking_benchmark_unavailable",
            f"unable to import betelgeuze_app.redocking_benchmark: {exc}",
            category="dependency_unavailable",
        ) from exc
    from pathlib import Path

    benchmark_kwargs: dict[str, Any] = {
        "max_cases": arguments.max_cases,
        "top_k": arguments.top_k,
        "seed": arguments.seed,
        "refine": arguments.refine,
    }
    if _supports_keyword(run_redocking_benchmark, "max_conformers"):
        benchmark_kwargs["max_conformers"] = arguments.conformers
    result = run_redocking_benchmark(
        Path(arguments.dataset_dir),
        Path(arguments.out_dir),
        **benchmark_kwargs,
    )
    _print_json(result)
    return 0


def _run_prepare(argv: list[str]) -> int:
    if not argv or argv[0] in {"--help", "-h"}:
        sys.stdout.write(_PREPARE_HELP)
        return 0 if argv else 2
    verb = _PREPARE_ALIASES.get(argv[0])
    if verb is None:
        raise FacadeError(
            "invalid_prepare_target",
            f"expected one of: {', '.join(sorted(_PREPARE_ALIASES))}; got {argv[0]!r}",
            category="invalid_request",
        )
    return UnifiedFacade().engine_main(
        [verb, *argv[1:]], mode="standalone", allow_execution=True
    )


def _run_report(argv: list[str]) -> int:
    return UnifiedFacade().engine_main(
        ["report", *argv], mode="standalone", allow_execution=True
    )


def _run_serve(host: str, port: int) -> int:
    try:
        from api.commercial_app import serve
    except ImportError as exc:
        raise FacadeError(
            "commercial_api_unavailable",
            f"unable to import api.commercial_app: {exc}",
            category="dependency_unavailable",
        ) from exc
    result = serve(host=host, port=port)
    return 0 if result is None else int(result)


def _pass_through(
    command: str,
    argv: list[str],
    *,
    allow_execution: bool = False,
) -> int:
    facade = UnifiedFacade()
    if command == "product":
        return facade.product_main(argv)
    if command == "engine-v2":
        if allow_execution:
            return facade.engine_main(argv, mode="dispatch", allow_execution=True)
        return facade.engine_main(argv, mode="dispatch")
    if allow_execution:
        return facade.engine_main(argv, mode="standalone", allow_execution=True)
    return facade.engine_main(argv, mode="standalone")


def main(argv: Sequence[str] | None = None) -> int:
    raw_arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        # Pass-through commands are handled before argparse sees their tokens.
        # This is required for verbatim forwarding of receiver options, their
        # order, and receiver-owned --help handling.
        # --allow-execution is a root option only: when it appears here (after
        # the subcommand) it remains part of the receiver's argv and never
        # grants the facade execution permission.
        if raw_arguments and raw_arguments[0] in _PASS_THROUGH_COMMANDS:
            return _pass_through(raw_arguments[0], raw_arguments[1:])

        # New commercial commands own option-like argv (for example
        # `dock --receptor ...`), so dispatch them before argparse consumes
        # those tokens. Their help text is still listed by the root parser.
        if raw_arguments and raw_arguments[0] in {
            "dock",
            "prepare",
            "report",
            "benchmark",
        }:
            command, rest = raw_arguments[0], raw_arguments[1:]
            if command == "dock":
                return _run_dock(rest)
            if command == "benchmark":
                return _run_benchmark(rest)
            if command == "prepare":
                return _run_prepare(rest)
            return _run_report(rest)

        # argparse's REMAINDER does not accept receiver argv that starts with
        # an option when a root option precedes the pass-through subcommand
        # (for example, "--allow-execution product --root /tmp/root
        # capabilities"). Handle the documented global opt-in here so the
        # receiver still sees its argv verbatim. Product remains read-only and
        # never receives execution permission.
        if (
            len(raw_arguments) >= 2
            and raw_arguments[0] == "--allow-execution"
            and raw_arguments[1] in _PASS_THROUGH_COMMANDS
        ):
            command = raw_arguments[1]
            return _pass_through(
                command,
                raw_arguments[2:],
                allow_execution=command != "product",
            )

        parser = _build_parser()
        arguments = parser.parse_args(raw_arguments)
        facade = UnifiedFacade()
        if arguments.command == "capabilities":
            payload = dict(facade.capabilities())
            features = _runtime_feature_capabilities()
            payload["features"] = features
            payload.update(_runtime_feature_booleans(features))
            payload.setdefault("claim_safe", False)
            payload.setdefault("calibrated", False)
            payload.setdefault("scientifically_validated", False)
            payload.setdefault("scientific_validity_green", False)
            payload.setdefault("product_qualified", False)
            _print_json(payload)
            return 0
        if arguments.command == "status":
            _print_json(facade.status())
            return 0
        if arguments.command == "doctor":
            result = facade.doctor()
            features = _runtime_feature_capabilities()
            result["packaging"] = packaging_manifest()
            result["runtime_capabilities"] = runtime_capabilities(features)
            result["features"] = features
            result.update(_runtime_feature_booleans(features))
            result["release_label"] = RELEASE_LABEL
            result["product_status"] = PRODUCT_STATUS
            result["claim_safe"] = CLAIM_SAFE
            result["calibrated"] = False
            result["scientifically_validated"] = False
            result["scientific_validity_green"] = False
            result["product_qualified"] = False
            result["engine_profile"] = "v2+ils+r35"
            if arguments.json:
                _print_json(result)
            else:
                sys.stdout.write(f"facade={result['facade_version']} healthy={result['healthy']}\n")
                for check in result["checks"]:
                    sys.stdout.write(
                        f"{check['status']:4} {check['check']}: {check.get('detail', '')}\n"
                    )
                capabilities = result["runtime_capabilities"]
                sys.stdout.write(
                    "runtime_capabilities: "
                    f"rust_native_cpu={'on' if capabilities['rust_native_cpu']['available'] else 'off'} "
                    f"rdkit_conformer_engine={'on' if capabilities['rdkit_conformer_engine']['available'] else 'off'} "
                    f"slim_api={'on' if capabilities['slim_api']['available'] else 'off'} "
                    f"molstar_viewer={'on' if capabilities['molstar_viewer']['available'] else 'off'}\n"
                    "runtime_features: "
                    f"guided_seeds={'on' if capabilities.get('guided_seeds') else 'off'} "
                    f"post_relax={'on' if capabilities.get('post_relax') else 'off'} "
                    f"hip_batch={'on' if capabilities.get('hip_batch') else 'off'}\n"
                )
            return 0 if result["healthy"] else 1
        if arguments.command in _PASS_THROUGH_COMMANDS:
            return _pass_through(
                arguments.command,
                arguments.args,
                allow_execution=arguments.allow_execution,
            )
        if arguments.command == "dock":
            return _run_dock(list(arguments.args))
        if arguments.command == "prepare":
            return _run_prepare(list(arguments.args))
        if arguments.command == "report":
            return _run_report(list(arguments.args))
        if arguments.command == "benchmark":
            return _run_benchmark(list(arguments.args))
        if arguments.command == "serve":
            return _run_serve(arguments.host, arguments.port)
        parser.error(f"unknown command: {arguments.command}")
        return 2
    except FacadeError as error:
        _print_error(error)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
