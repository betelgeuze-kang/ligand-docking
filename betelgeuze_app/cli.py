"""Command-line entry point for the read-only-by-default unified facade."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence

from .contracts import FacadeError
from .facade import FACADE_VERSION, UnifiedFacade


_PASS_THROUGH_COMMANDS = frozenset({"product", "engine-v2", "engine-v2-standalone"})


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
        prog="betelgeuze-app",
        description=(
            "Read-only-by-default unified facade over the Betelgeuze product and "
            "Engine v2. Engine write/execution delegation requires --allow-execution."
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
    return parser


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
        parser.error(f"unknown command: {arguments.command}")
        return 2
    except FacadeError as error:
        _print_error(error)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
