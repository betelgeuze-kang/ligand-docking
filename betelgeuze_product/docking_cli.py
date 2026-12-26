"""Product CLI composition over the independently installable Engine v2 CLI."""

from __future__ import annotations

import sys

def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments in (["--version"], ["-V"]):
        sys.stdout.write(
            "betelgeuze-dock v0.13.0-beta (Public Beta, claim_safe=False; "
            "flagship preset beta-r35 = v2 + Rust ILS + R3.5-MC-B0)\n"
        )
        return 0
    if arguments and arguments[0] == "doctor":
        from betelgeuze_app.cli import main as app_cli_main

        return app_cli_main(["doctor", *arguments[1:]])
    # One-click product flagship docking: ``betelgeuze-dock dock ...`` (or the
    # explicit ``--preset beta-r35`` invocation) routes through the full
    # v2 + Rust ILS + R3.5-MC-B0 pipeline without importing the legacy
    # synthetic standalone CLI or torch.
    if arguments and arguments[0] in {"dock", "beta-dock", "full-dock"}:
        from betelgeuze_app.cli import _run_dock

        return _run_dock(arguments[1:])
    if arguments and any(
        token in arguments
        for token in (
            "--preset", "--receptor", "--receptor-path", "--ligand", "--ligand-path",
            "--scorer", "--scorer-version", "--search-engine", "--rescorer",
            "--rescorer-model",
        )
    ):
        from betelgeuze_app.cli import _run_dock

        return _run_dock(arguments)
    if arguments and arguments[0] == "prepared-jobs":
        from .prepared_lifecycle_cli import main as prepared_jobs_main

        return prepared_jobs_main(arguments[1:])

    if arguments in (["--help"], ["-h"]):
        import argparse

        parser = argparse.ArgumentParser(
            prog="betelgeuze-dock",
            description="Claim-blocked standalone CPU docking over canonical prepared inputs.",
            epilog=(
                "Betelgeuze v0.13.0-beta Public Beta (claim_safe=False). "
                "Flagship docking: betelgeuze-dock dock ... (default beta-v0.5 profile: "
                "v2 + Rust ILS + R3.5-MC-B0). "
                "Installed prepared-molecule research: "
                "betelgeuze-dock prepared-refine --help; "
                "betelgeuze-dock prepared-jobs --help"
            ),
        )
        subparsers = parser.add_subparsers(dest="command", required=True)
        for subcommand in (
            "prepare-receptor",
            "prepare-ligands",
            "define-pocket",
            "dock",
            "verify",
            "report",
            "doctor",
        ):
            subparsers.add_parser(subcommand)
        parser.print_help()
        return 0

    from betelgeuze_engine_v2 import standalone_cli as engine_cli

    if not arguments or arguments[0] != "prepared-refine":
        return engine_cli.main(arguments)

    from .prepared_refinement_cli import add_arguments, dispatch

    try:
        parser = engine_cli._CanonicalArgumentParser(
            prog="betelgeuze-dock prepared-refine",
            description="Bounded prepared-molecule Fourier refinement and retained-result report.",
        )
        add_arguments(parser)
        prepared = parser.parse_args(arguments[1:])
        document, exit_code = dispatch(prepared)
        engine_cli._write_output(
            document, prepared.output, overwrite=False,
            input_paths=(prepared.protocol,),
        )
        return exit_code
    except Exception as exc:
        sys.stderr.buffer.write(engine_cli._canonical_bytes(engine_cli._failure_document(exc)) + b"\n")
        sys.stderr.buffer.flush()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
