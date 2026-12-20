"""CLI contract regression tests for the facade pass-through boundary.

These tests use recording mocks for the owning product and Engine CLIs.  They
do not execute a product, docking, or standalone command.  Tests marked
``xfail(strict=False)`` pin the current Phase 2.1 flag-placement wording; W1
owns ``betelgeuze_app/cli.py`` and ``facade.py`` and may intentionally change
that spelling during Phase 2.2, in which case MAIN should reconcile them at
integration rather than changing the receiver boundary.
"""

from __future__ import annotations

import json

import pytest

from betelgeuze_app.cli import main as cli_main
from betelgeuze_engine_v2 import cli_dispatch, standalone_cli
from betelgeuze_product import cli as product_cli


def test_product_pass_through_is_verbatim(monkeypatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(
        product_cli,
        "main",
        lambda argv: calls.append(list(argv)) or 21,
    )
    tokens = ["--root", "/tmp/root", "--pretty", "capabilities", "--", "tail"]

    assert cli_main(["product", *tokens]) == 21
    assert calls == [tokens]


def test_engine_read_only_default_and_help_tokens_are_verbatim(monkeypatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(
        cli_dispatch,
        "main",
        lambda argv: calls.append(list(argv)) or 22,
    )
    verify_tokens = ["verify-result", "--input", "result.json", "--", "extra"]

    assert cli_main(["engine-v2", *verify_tokens]) == 22
    assert cli_main(["engine-v2", "--help"]) == 22
    assert calls == [verify_tokens, ["--help"]]


def test_engine_write_and_standalone_are_blocked_without_reaching_receivers(
    monkeypatch, capsys
) -> None:
    calls: list[list[str]] = []

    def _forbid(argv):
        calls.append(list(argv))
        raise AssertionError(f"receiver must not be called: {argv!r}")

    monkeypatch.setattr(cli_dispatch, "main", _forbid)
    monkeypatch.setattr(standalone_cli, "main", _forbid)

    blocked_commands = [
        ["engine-v2", "dock-canonical", "--receptor", "r.pdb", "--output", "result.json"],
        ["engine-v2", "verify-result", "--input", "result.json", "--output", "receipt.json"],
        [
            "engine-v2-standalone",
            "prepare-receptor",
            "--input",
            "r.pdb",
            "--output",
            "prepared.json",
        ],
    ]
    for argv in blocked_commands:
        assert cli_main(argv) == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        error = json.loads(captured.err)
        assert error["code"] == "read_only_violation"
        assert error["details"]["requires_opt_in"] == "allow_execution"

    assert calls == []


def test_global_allow_execution_before_engine_and_standalone_forwards_without_flag(
    monkeypatch,
) -> None:
    dispatch_calls: list[list[str]] = []
    standalone_calls: list[list[str]] = []
    monkeypatch.setattr(
        cli_dispatch,
        "main",
        lambda argv: dispatch_calls.append(list(argv)) or 23,
    )
    monkeypatch.setattr(
        standalone_cli,
        "main",
        lambda argv: standalone_calls.append(list(argv)) or 24,
    )

    dispatch_tokens = [
        "dock-canonical",
        "--receptor",
        "r.pdb",
        "--output",
        "result.json",
        "--overwrite",
    ]
    standalone_tokens = [
        "prepare-receptor",
        "--output",
        "prepared.json",
        "--input",
        "r.pdb",
        "--overwrite",
    ]

    assert cli_main(["--allow-execution", "engine-v2", *dispatch_tokens]) == 23
    assert (
        cli_main(
            ["--allow-execution", "engine-v2-standalone", *standalone_tokens]
        )
        == 24
    )
    assert dispatch_calls == [dispatch_tokens]
    assert standalone_calls == [standalone_tokens]


@pytest.mark.xfail(
    strict=False,
    reason=(
        "W1 owns cli.py/facade.py and may add subcommand-local --allow-execution "
        "during Phase 2.2; MAIN reconciles this placement test at integration"
    ),
)
def test_allow_execution_after_subcommand_is_not_a_facade_opt_in(
    monkeypatch, capsys
) -> None:
    calls: list[list[str]] = []

    def _forbid(argv):
        calls.append(list(argv))
        raise AssertionError(f"receiver must not be called: {argv!r}")

    monkeypatch.setattr(standalone_cli, "main", _forbid)
    assert (
        cli_main(
            [
                "engine-v2-standalone",
                "--allow-execution",
                "prepare-receptor",
                "--input",
                "r.pdb",
                "--output",
                "prepared.json",
            ]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["code"] == "read_only_violation"
    assert calls == []


@pytest.mark.xfail(
    strict=False,
    reason=(
        "W1 owns cli.py/facade.py and may change pass-through flag placement; "
        "MAIN reconciles this token-preservation test at integration"
    ),
)
def test_allow_execution_after_dispatch_command_stays_in_receiver_tokens(
    monkeypatch,
) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(
        cli_dispatch,
        "main",
        lambda argv: calls.append(list(argv)) or 25,
    )
    tokens = ["verify-result", "--input", "result.json", "--allow-execution"]
    assert cli_main(["engine-v2", *tokens]) == 25
    assert calls == [tokens]
