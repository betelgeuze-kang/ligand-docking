"""Command-line entry point for the read-only-by-default unified facade."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence

from .contracts import FacadeError
from .facade import FACADE_VERSION, UnifiedFacade
from .packaging_manifest import packaging_manifest


_PASS_THROUGH_COMMANDS = frozenset({"product", "engine-v2", "engine-v2-standalone"})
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
            "Betelgeuze commercial product CLI: diagnose the installation, prepare "
            "inputs, dock ligands, report results, or serve the product API."
        ),
    )
    parser.add_argument("--version", action="version", version=FACADE_VERSION)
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
        description="Run the end-to-end commercial docking pipeline.",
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
    return parser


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
    result = run_docking_pipeline(
        receptor_path=Path(arguments.receptor_path),
        ligand_path=Path(arguments.ligand_path),
        out_dir=Path(arguments.out_dir),
        pocket=pocket,
        top_k=arguments.top_k,
        refine=arguments.refine,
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

    result = run_redocking_benchmark(
        Path(arguments.dataset_dir),
        Path(arguments.out_dir),
        max_cases=arguments.max_cases,
        top_k=arguments.top_k,
        seed=arguments.seed,
        refine=arguments.refine,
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
            _print_json(facade.capabilities())
            return 0
        if arguments.command == "status":
            _print_json(facade.status())
            return 0
        if arguments.command == "doctor":
            result = facade.doctor()
            result["packaging"] = packaging_manifest()
            if arguments.json:
                _print_json(result)
            else:
                sys.stdout.write(f"facade={result['facade_version']} healthy={result['healthy']}\n")
                for check in result["checks"]:
                    sys.stdout.write(
                        f"{check['status']:4} {check['check']}: {check.get('detail', '')}\n"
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
