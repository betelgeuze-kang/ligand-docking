from __future__ import annotations

import json
from pathlib import Path

import pytest

from betelgeuze_app import cli as app_cli
from betelgeuze_app.cli import main as cli_main
from betelgeuze_app.contracts import FacadeError
from betelgeuze_app.facade import UnifiedFacade
from betelgeuze_engine_v2 import cli_dispatch, standalone_cli
from betelgeuze_product import cli as product_cli


class _RecordingFacade:
    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str]]] = []
        self.allow_execution_flags: list[bool] = []

    def product_main(self, argv):
        self.calls.append(("product", list(argv)))
        return 11

    def engine_main(self, argv, *, mode="dispatch", allow_execution=False):
        self.calls.append((mode, list(argv)))
        self.allow_execution_flags.append(allow_execution)
        return 12 if mode == "dispatch" else 13


@pytest.mark.parametrize(
    ("argv", "expected_call", "expected_code"),
    [
        (
            ["product", "--root", "/tmp/root", "--pretty", "capabilities"],
            [("product", ["--root", "/tmp/root", "--pretty", "capabilities"])],
            11,
        ),
        (
            ["product", "--status"],
            [("product", ["--status"])],
            11,
        ),
        (
            ["product", "--", "--status", "x"],
            [("product", ["--", "--status", "x"])],
            11,
        ),
        (
            [
                "engine-v2",
                "verify-result",
                "--output",
                "result.json",
                "--input",
                "input.json",
                "--overwrite",
            ],
            [
                (
                    "dispatch",
                    [
                        "verify-result",
                        "--output",
                        "result.json",
                        "--input",
                        "input.json",
                        "--overwrite",
                    ],
                )
            ],
            12,
        ),
        (
            ["engine-v2", "--help"],
            [("dispatch", ["--help"])],
            12,
        ),
        (
            [
                "engine-v2-standalone",
                "prepare-receptor",
                "--output",
                "prepared.json",
                "--input",
                "receptor.pdb",
                "--overwrite",
            ],
            [
                (
                    "standalone",
                    [
                        "prepare-receptor",
                        "--output",
                        "prepared.json",
                        "--input",
                        "receptor.pdb",
                        "--overwrite",
                    ],
                )
            ],
            13,
        ),
        (
            ["engine-v2-standalone", "--help"],
            [("standalone", ["--help"])],
            13,
        ),
    ],
)
def test_cli_pass_through_forwards_exact_tokens(
    argv, expected_call, expected_code, monkeypatch
):
    fake = _RecordingFacade()
    monkeypatch.setattr(app_cli, "UnifiedFacade", lambda: fake)

    assert cli_main(argv) == expected_code
    assert fake.calls == expected_call


def test_global_opt_in_before_pass_through_keeps_option_leading_receiver_argv(
    monkeypatch,
):
    fake = _RecordingFacade()
    monkeypatch.setattr(app_cli, "UnifiedFacade", lambda: fake)
    product_tokens = ["--root", "/tmp/root", "capabilities"]
    engine_tokens = ["--help"]
    standalone_tokens = ["--help"]

    assert cli_main(["--allow-execution", "product", *product_tokens]) == 11
    assert cli_main(["--allow-execution", "engine-v2", *engine_tokens]) == 12
    assert (
        cli_main(["--allow-execution", "engine-v2-standalone", *standalone_tokens])
        == 13
    )

    assert fake.calls == [
        ("product", product_tokens),
        ("dispatch", engine_tokens),
        ("standalone", standalone_tokens),
    ]
    assert fake.allow_execution_flags == [True, True]


def test_global_allow_execution_with_product_remains_read_only(monkeypatch):
    product_calls: list[list[str]] = []
    engine_calls: list[list[str]] = []
    monkeypatch.setattr(
        product_cli,
        "main",
        lambda argv: product_calls.append(list(argv)) or 23,
    )
    monkeypatch.setattr(
        cli_dispatch,
        "main",
        lambda argv: engine_calls.append(list(argv)) or 24,
    )
    product_tokens = ["--root", "/tmp/root", "capabilities"]

    assert cli_main(["--allow-execution", "product", *product_tokens]) == 23
    assert product_calls == [product_tokens]
    assert engine_calls == []


def test_cli_and_facade_forward_identical_argument_lists(monkeypatch):
    calls: dict[str, list[list[str]]] = {
        "product": [],
        "dispatch": [],
        "standalone": [],
    }
    monkeypatch.setattr(
        product_cli,
        "main",
        lambda argv: calls["product"].append(list(argv)) or 0,
    )
    monkeypatch.setattr(
        cli_dispatch,
        "main",
        lambda argv: calls["dispatch"].append(list(argv)) or 0,
    )
    monkeypatch.setattr(
        standalone_cli,
        "main",
        lambda argv: calls["standalone"].append(list(argv)) or 0,
    )
    facade = UnifiedFacade()

    product_tokens = ["--root", "/tmp/root", "capabilities", "--pretty"]
    dispatch_tokens = ["verify-result", "--input", "i.json"]
    standalone_tokens = ["prepare-receptor", "--output", "p.json", "--input", "r.pdb"]

    assert cli_main(["product", *product_tokens]) == 0
    assert facade.product_main(product_tokens) == 0
    assert cli_main(["engine-v2", *dispatch_tokens]) == 0
    assert facade.engine_main(dispatch_tokens, mode="dispatch") == 0
    assert (
        cli_main(["--allow-execution", "engine-v2-standalone", *standalone_tokens])
        == 0
    )
    assert (
        facade.engine_main(standalone_tokens, mode="standalone", allow_execution=True)
        == 0
    )

    assert calls["product"] == [product_tokens, product_tokens]
    assert calls["dispatch"] == [dispatch_tokens, dispatch_tokens]
    assert calls["standalone"] == [standalone_tokens, standalone_tokens]


def test_cli_product_example_uses_same_owning_parser(monkeypatch):
    tokens = ["--root", "/tmp/root", "--pretty", "capabilities"]
    parsed_by_direct_parser = vars(product_cli.parse_args(tokens))
    captured_namespaces: list[dict] = []

    def fake_main(argv):
        captured_namespaces.append(vars(product_cli.parse_args(argv)))
        return 0

    monkeypatch.setattr(product_cli, "main", fake_main)
    assert cli_main(["product", *tokens]) == 0
    assert captured_namespaces == [parsed_by_direct_parser]


def test_documented_examples_parse_with_owning_parsers():
    product_cli.parse_args(["capabilities"])
    cli_dispatch._verification_parser().parse_args(["--input", "result.json"])
    standalone_cli._parser().parse_args(
        ["prepare-receptor", "--input", "receptor.pdb", "--output", "prepared.json"]
    )


def test_pass_through_help_is_handled_by_receiver_not_facade(capsys):
    assert cli_main(["engine-v2", "--help"]) == 0
    output = capsys.readouterr().out
    assert "betelgeuze-engine-v2" in output
    assert "usage: betelgeuze-app" not in output


def test_facade_error_is_reported_as_structured_stderr(monkeypatch, capsys):
    error = FacadeError(
        "product_cli_unavailable",
        "unable to import product CLI",
        category="dependency_unavailable",
    )

    class _FailingFacade:
        def product_main(self, argv):
            raise error

    monkeypatch.setattr(app_cli, "UnifiedFacade", lambda: _FailingFacade())
    assert cli_main(["product", "capabilities"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err) == error.to_dict()


def test_product_usage_error_stays_receiver_owned(capsys):
    with pytest.raises(SystemExit) as exc_info:
        cli_main(["product", "--status"])
    assert exc_info.value.code == 2
    error_output = capsys.readouterr().err
    assert "usage:" in error_output
    assert "error:" in error_output


def test_engine_dispatch_usage_error_stays_receiver_owned(capsys):
    with pytest.raises(SystemExit) as exc_info:
        cli_main(["engine-v2", "verify-result"])
    assert exc_info.value.code == 2
    assert "--input" in capsys.readouterr().err


def test_standalone_usage_error_is_structured_return_not_facade_error(capsys):
    assert (
        cli_main(
            ["--allow-execution", "engine-v2-standalone", "prepare-receptor"]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["status"] == "failure"
    assert payload["error_code"] == "engine_v2_cli_failed"


def test_app_parser_usage_error_remains_argparse_owned(capsys):
    with pytest.raises(SystemExit) as exc_info:
        cli_main(["not-a-command"])
    assert exc_info.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize("abbreviated_flag", ["--allow", "--allowe", "--allow-execu"])
def test_cli_abbreviated_allow_execution_does_not_grant_permission(
    abbreviated_flag, monkeypatch, capsys
):
    import betelgeuze_engine_v2.cli_dispatch as engine_dispatch

    def forbidden(argv):
        raise AssertionError(f"owning CLI must not be called: {argv!r}")

    monkeypatch.setattr(engine_dispatch, "main", forbidden)
    with pytest.raises(SystemExit) as exc_info:
        cli_main(
            [
                abbreviated_flag,
                "engine-v2",
                "dock-canonical",
                "--receptor",
                "r.pdb",
            ]
        )
    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "unrecognized arguments" in captured.err


def test_root_and_subparser_abbreviations_are_disabled(capsys):
    with pytest.raises(SystemExit) as root_exc:
        cli_main(["--vers"])
    assert root_exc.value.code == 2
    assert capsys.readouterr().out == ""

    with pytest.raises(SystemExit) as subparser_exc:
        cli_main(["doctor", "--j"])
    assert subparser_exc.value.code == 2
    assert capsys.readouterr().out == ""


def test_read_only_verify_keeps_trailing_allow_execution_in_receiver_argv(monkeypatch):
    calls: list[list[str]] = []
    monkeypatch.setattr(
        cli_dispatch,
        "main",
        lambda argv: calls.append(list(argv)) or 0,
    )
    tokens = ["verify-result", "--input", "result.json", "--allow-execution"]

    assert cli_main(["engine-v2", *tokens]) == 0
    assert calls == [tokens]


def test_cli_main_reads_sys_argv_without_rewriting(monkeypatch):
    fake = _RecordingFacade()
    monkeypatch.setattr(app_cli, "UnifiedFacade", lambda: fake)
    monkeypatch.setattr(
        app_cli.sys,
        "argv",
        ["betelgeuze-app", "engine-v2", "--help", "--", "extra"],
    )
    assert cli_main(None) == 12
    assert fake.calls == [("dispatch", ["--help", "--", "extra"])]
