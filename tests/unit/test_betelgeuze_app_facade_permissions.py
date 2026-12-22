from __future__ import annotations

import json
from pathlib import Path

import pytest

from betelgeuze_app.capabilities import build_capability_snapshot
from betelgeuze_app.cli import main as cli_main
from betelgeuze_app.contracts import FacadeError
from betelgeuze_app.facade import UnifiedFacade


ROOT = Path(__file__).resolve().parents[2]


def _forbid_engine_call(argv):
    raise AssertionError(f"owning CLI must not be called: {argv!r}")


def test_dispatch_write_and_execution_are_blocked_by_default(monkeypatch):
    import betelgeuze_engine_v2.cli_dispatch as engine_dispatch

    monkeypatch.setattr(engine_dispatch, "main", _forbid_engine_call)
    facade = UnifiedFacade(ROOT)
    blocked = (
        ["dock-canonical", "--receptor", "r.pdb", "--output", "result.json"],
        ["pocket-from-reference", "--reference-ligand", "ref.sdf", "--output", "pocket.json"],
        ["verify-result", "--input", "result.json", "--output", "receipt.json"],
        ["verify-result", "--input", "result.json", "--output=receipt.json"],
        [
            "verify-result",
            "--input",
            "result.json",
            "--output",
            "receipt.json",
            "--allow-execution",
        ],
        [
            "verify-bundle",
            "--result",
            "result.json",
            "--receptor",
            "receptor.json",
            "--ligand",
            "ligand.json",
            "--pocket",
            "pocket.json",
            "--output",
            "receipt.json",
        ],
        ["unknown-engine-command"],
    )
    for argv in blocked:
        with pytest.raises(FacadeError) as exc_info:
            facade.engine_main(argv)
        error = exc_info.value
        assert error.code == "read_only_violation"
        assert error.category == "permission_denied"
        assert error.details["mode"] == "dispatch"
        assert error.details["command"] == argv[0]
        assert error.details["requires_opt_in"] == "allow_execution"
        if argv[0] in {"verify-result", "verify-bundle"} and (
            "--output" in argv or any(item.startswith("--output=") for item in argv)
        ):
            assert error.details["option"] == "--output"

    for argv in (
        ["verify-result", "--input", "result.json", "--out", "receipt.json"],
        [
            "verify-bundle",
            "--result",
            "result.json",
            "--receptor",
            "receptor.json",
            "--ligand",
            "ligand.json",
            "--pocket",
            "pocket.json",
            "--ou=receipt.json",
        ],
    ):
        with pytest.raises(FacadeError) as exc_info:
            facade.engine_main(argv)
        assert exc_info.value.details["option"] == "--output"


def test_dispatch_read_only_verification_is_delegated_without_rewriting(monkeypatch):
    import betelgeuze_engine_v2.cli_dispatch as engine_dispatch

    calls: list[list[str]] = []
    monkeypatch.setattr(
        engine_dispatch,
        "main",
        lambda argv: calls.append(argv) or 9,
    )
    facade = UnifiedFacade(ROOT)
    result_argv = ["verify-result", "--input", "result.json"]
    bundle_argv = [
        "verify-bundle",
        "--result",
        "result.json",
        "--receptor",
        "receptor.json",
        "--ligand",
        "ligand.json",
        "--pocket",
        "pocket.json",
    ]

    assert facade.engine_main(result_argv) == 9
    assert facade.engine_main(bundle_argv) == 9
    assert facade.engine_main(["--help"]) == 9
    assert calls == [result_argv, bundle_argv, ["--help"]]


def test_standalone_commands_require_opt_in(monkeypatch):
    import betelgeuze_engine_v2.standalone_cli as standalone_cli

    calls: list[list[str]] = []
    monkeypatch.setattr(
        standalone_cli,
        "main",
        lambda argv: calls.append(argv) or 7,
    )
    facade = UnifiedFacade(ROOT)
    commands = (
        ["prepare-receptor", "--input", "r.pdb", "--output", "r.json"],
        ["prepare-ligands", "--input", "l.sdf", "--output-dir", "prepared"],
        ["define-pocket", "--center", "0", "0", "0", "--output", "pocket.json"],
        [
            "dock",
            "--receptor",
            "r.json",
            "--ligand",
            "l.json",
            "--pocket",
            "pocket.json",
            "--seed",
            "0",
            "--output",
            "result.json",
        ],
        ["verify", "--result", "result.json", "--output", "receipt.json"],
        ["report", "--result", "result.json", "--output", "report.json"],
        ["unknown-engine-command"],
    )
    for argv in commands:
        with pytest.raises(FacadeError) as exc_info:
            facade.engine_main(argv, mode="standalone")
        error = exc_info.value
        assert error.code == "read_only_violation"
        assert error.category == "permission_denied"
        assert error.details["mode"] == "standalone"
        assert error.details["command"] == argv[0]
        assert error.details["requires_opt_in"] == "allow_execution"
    assert calls == []

    verify_argv = ["verify", "--result", "result.json", "--output", "receipt.json"]
    assert (
        facade.engine_main(verify_argv, mode="standalone", allow_execution=True)
        == 7
    )
    assert calls == [verify_argv]


def test_allow_execution_delegates_write_and_execution_without_rewriting(monkeypatch):
    import betelgeuze_engine_v2.cli_dispatch as engine_dispatch
    import betelgeuze_engine_v2.standalone_cli as standalone_cli

    calls: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        engine_dispatch,
        "main",
        lambda argv: calls.append(("dispatch", argv)) or 13,
    )
    monkeypatch.setattr(
        standalone_cli,
        "main",
        lambda argv: calls.append(("standalone", argv)) or 14,
    )
    facade = UnifiedFacade(ROOT)
    dispatch_argv = ["dock-canonical", "--receptor", "r.pdb", "--output", "result.json"]
    standalone_argv = ["dock", "--receptor", "r.json", "--output", "result.json"]

    assert facade.engine_main(dispatch_argv, allow_execution=True) == 13
    assert (
        facade.engine_main(standalone_argv, mode="standalone", allow_execution=True)
        == 14
    )
    assert calls == [
        ("dispatch", dispatch_argv),
        ("standalone", standalone_argv),
    ]


def test_cli_requires_allow_execution_flag_for_engine_delegation(monkeypatch, capsys):
    import betelgeuze_engine_v2.cli_dispatch as engine_dispatch
    import betelgeuze_engine_v2.standalone_cli as standalone_cli

    calls: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        engine_dispatch,
        "main",
        lambda argv: calls.append(("dispatch", argv)) or 17,
    )
    monkeypatch.setattr(
        standalone_cli,
        "main",
        lambda argv: calls.append(("standalone", argv)) or 18,
    )

    blocked_dispatch = ["engine-v2", "dock-canonical", "--receptor", "r.pdb"]
    assert cli_main(blocked_dispatch) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["code"] == "read_only_violation"
    assert error["category"] == "permission_denied"
    assert error["details"]["requires_opt_in"] == "allow_execution"
    assert calls == []

    blocked_standalone = [
        "engine-v2-standalone",
        "verify",
        "--result",
        "result.json",
        "--output",
        "receipt.json",
    ]
    assert cli_main(blocked_standalone) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["code"] == "read_only_violation"
    assert error["details"]["mode"] == "standalone"
    assert calls == []

    allowed_argv = ["dock-canonical", "--receptor", "r.pdb", "--output", "result.json"]
    assert cli_main(["--allow-execution", "engine-v2", *allowed_argv]) == 17
    assert calls == [("dispatch", allowed_argv)]


def test_cli_after_command_allow_execution_does_not_grant_permission(
    monkeypatch, capsys
):
    import betelgeuze_engine_v2.cli_dispatch as engine_dispatch
    import betelgeuze_engine_v2.standalone_cli as standalone_cli

    monkeypatch.setattr(engine_dispatch, "main", _forbid_engine_call)
    monkeypatch.setattr(standalone_cli, "main", _forbid_engine_call)
    cases = (
        (
            ["engine-v2", "dock-canonical", "--allow-execution"],
            "dispatch",
        ),
        (
            [
                "engine-v2",
                "verify-result",
                "--input",
                "result.json",
                "--output",
                "receipt.json",
                "--allow-execution",
            ],
            "dispatch",
        ),
        (
            ["engine-v2-standalone", "dock", "--allow-execution"],
            "standalone",
        ),
    )

    for argv, mode in cases:
        assert cli_main(argv) == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        error = json.loads(captured.err)
        assert error["code"] == "read_only_violation"
        assert error["category"] == "permission_denied"
        assert error["details"]["mode"] == mode
        assert error["details"]["requires_opt_in"] == "allow_execution"


def test_capability_flags_and_runtime_boundary_agree(monkeypatch):
    import betelgeuze_engine_v2.cli_dispatch as engine_dispatch

    monkeypatch.setattr(engine_dispatch, "main", _forbid_engine_call)
    snapshot = build_capability_snapshot(ROOT)
    policy = snapshot["policy"]
    assert policy["read_only"] is True
    assert policy["execution_enabled"] is False
    assert policy["customer_execution_enabled"] is False
    assert "allow_execution" in policy["description"]
    assert all(row["execution_enabled"] is False for row in snapshot["capabilities"])
    assert all(row["customer_execution_enabled"] is False for row in snapshot["capabilities"])
    assert snapshot["summary"]["execution_enabled_count"] == 0
    assert snapshot["summary"]["customer_execution_enabled_count"] == 0

    facade = UnifiedFacade(ROOT)
    with pytest.raises(FacadeError) as exc_info:
        facade.engine_main(["dock-canonical"])
    assert exc_info.value.code == "read_only_violation"

    doctor = facade.doctor()
    statuses = {item["check"]: item["status"] for item in doctor["checks"]}
    assert doctor["healthy"] is True
    assert statuses["capability_execution_locked"] == "pass"
    assert statuses["facade_read_only_policy"] == "pass"
    assert statuses["engine_delegation_requires_opt_in"] == "pass"
