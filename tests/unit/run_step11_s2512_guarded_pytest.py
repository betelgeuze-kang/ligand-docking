"""Run the guard-only Stage 2.5.12 suite in a dedicated child process.

Usage from the repository root:
    python3 tests/unit/run_step11_s2512_guarded_pytest.py \
        [--guard-snapshot SNAPSHOT_JSON] [pytest args...]

With no explicit test path the two fixed guarded files (57 tests) are used.
Only those fixed files (or their compatibility aliases) may be selected; a
directory target is rejected so the thin compatibility wrappers are never
collected in the guarded child.  The guard is installed before pytest is
imported.  The runner refuses to start when the guarded-child marker is
already set.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CHILD_ENV = "STEP11_S2512_GUARDED_CHILD"
DEFAULT_TARGETS = (
    str(HERE / "step11_s2512_candidate_reevaluation_guarded.py"),
    str(HERE / "step11_s2512_trace_synthetic_guarded.py"),
)
ALIASES = {
    "test_step11_s2510_candidate_reevaluation.py": (
        "step11_s2512_candidate_reevaluation_guarded.py"
    ),
    "test_docking_trace_synthetic.py": "step11_s2512_trace_synthetic_guarded.py",
}
GUARD_BLOCKED_EXIT_CODE = 3


def _blocked_rejection_reasons(snapshot: dict[str, object]) -> list[str]:
    reasons: list[str] = []
    blocked_count = snapshot.get("blocked_count")
    lifetime_count = snapshot.get("blocked_lifetime_count")
    if type(blocked_count) is not int or blocked_count != 0:
        reasons.append("blocked_count_nonzero_or_invalid")
    if type(lifetime_count) is not int or lifetime_count != 0:
        reasons.append("blocked_lifetime_count_nonzero_or_invalid")
    if (
        type(blocked_count) is int
        and type(lifetime_count) is int
        and blocked_count != lifetime_count
    ):
        reasons.append("blocked_count_lifetime_mismatch")
    blocked = snapshot.get("blocked")
    if not isinstance(blocked, list) or blocked:
        reasons.append("blocked_evidence_nonempty_or_invalid")
    return reasons


def _rewrite_target(argument: str) -> str:
    if "::" in argument:
        path_text, separator, remainder = argument.partition("::")
        suffix = separator + remainder
    else:
        path_text, suffix = argument, ""
    if not path_text.endswith(".py"):
        return argument
    path = Path(path_text)
    if not path.is_absolute():
        path = Path.cwd() / path
    resolved = path.resolve()
    if resolved.parent == HERE and resolved.name in ALIASES:
        return str(HERE / ALIASES[resolved.name]) + suffix
    return argument


def _looks_like_test_argument(argument: str) -> bool:
    if argument.startswith("-"):
        return False
    path_text = argument.split("::", 1)[0]
    return path_text.endswith(".py") or Path(path_text).is_dir()


def _resolve_target_path(argument: str) -> Path | None:
    path_text = argument.split("::", 1)[0]
    if not path_text.endswith(".py") and not Path(path_text).is_dir():
        return None
    path = Path(path_text)
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def main(argv: list[str]) -> int:
    if os.environ.get(CHILD_ENV) == "1":
        print("refusing recursive guarded runner invocation", file=sys.stderr)
        return 2
    args = list(argv)
    snapshot_text = None
    if "--guard-snapshot" in args:
        index = args.index("--guard-snapshot")
        if index + 1 >= len(args):
            print("--guard-snapshot requires a path", file=sys.stderr)
            return 2
        snapshot_text = args[index + 1]
        del args[index : index + 2]
    args = [_rewrite_target(argument) for argument in args]
    if not any(_looks_like_test_argument(argument) for argument in args):
        args = [*DEFAULT_TARGETS, *args]
    allowed_targets = {(HERE / name).resolve() for name in ALIASES.values()}
    for argument in args:
        target = _resolve_target_path(argument)
        if target is None:
            continue
        if target.is_dir():
            print(
                "guarded runner accepts only explicit guarded suite files, not directories",
                file=sys.stderr,
            )
            return 2
        if target not in allowed_targets:
            print(
                f"guarded runner only accepts the fixed guarded suites: {argument}",
                file=sys.stderr,
            )
            return 2

    os.environ[CHILD_ENV] = "1"
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    for entry in (str(HERE), str(REPO)):
        if entry not in sys.path:
            sys.path.insert(0, entry)

    import step11_s2512_guard as guard  # noqa: E402

    guard.install_guard()
    guard.reset_call_log()

    import pytest  # noqa: E402

    exit_code = int(pytest.main(args))
    snapshot = guard.guard_snapshot()
    snapshot["pytest_exit_code"] = exit_code
    rejection_reasons = _blocked_rejection_reasons(snapshot)
    runner_exit_code = (
        exit_code if exit_code != 0 else GUARD_BLOCKED_EXIT_CODE
    ) if rejection_reasons else exit_code
    snapshot["guard_blocked_rejection"] = bool(rejection_reasons)
    snapshot["guard_rejection_reasons"] = rejection_reasons
    snapshot["runner_exit_code"] = runner_exit_code
    text = json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True)
    if snapshot_text:
        Path(snapshot_text).write_text(text + "\n", encoding="utf-8")
    print("\nGUARD_SNAPSHOT " + text)
    if rejection_reasons:
        print(
            "guarded runner rejected blocked execution surface: "
            + ", ".join(rejection_reasons),
            file=sys.stderr,
        )
    return runner_exit_code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
