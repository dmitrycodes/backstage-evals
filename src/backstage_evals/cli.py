"""The command line: run one case under one or more arms, several repeats."""

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any

from backstage_evals.arm import ARMS_DIR, Arm, ArmError, load_arm
from backstage_evals.case import (
    CASE_FILE_SUFFIX,
    CASES_DIR,
    SAFE_NAME,
    Case,
    CaseFileError,
    load_case,
)
from backstage_evals.claude_result import ClaudeResultError
from backstage_evals.graded_copy import GradeError
from backstage_evals.preamble import PreambleError, load_preamble
from backstage_evals.result import RunResult
from backstage_evals.run import run_one

HIDDEN_TESTS_ENV = "HIDDEN_TESTS_ROOT"
# More runs than this need --yes: a real run costs agent tokens.
MAX_RUNS_WITHOUT_YES = 6
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130


class _Stats:
    """What happened to the runs of one arm."""

    def __init__(self) -> None:
        self.recorded = 0
        self.passed = 0
        self.raised = 0


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return EXIT_USAGE


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="backstage-evals")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser(
        "run", help="run one case under one or more arms, several repeats"
    )
    run.add_argument("--case", required=True, help="the name of a case in cases/")
    run.add_argument(
        "--arms", required=True, help="arm names in arms/, separated by commas"
    )
    run.add_argument(
        "--repeats", required=True, help="how many times to run each arm (1 or more)"
    )
    run.add_argument(
        "--yes",
        action="store_true",
        help=f"allow more than {MAX_RUNS_WITHOUT_YES} runs",
    )
    run.add_argument(
        "--keep", action="store_true", help="keep the run folders after each run"
    )
    return parser


def _parse_repeats(text: str) -> int:
    if not re.fullmatch(r"[0-9]+", text) or int(text) < 1:
        raise ValueError(f"--repeats must be a whole number of 1 or more, got {text!r}")
    return int(text)


def _parse_arm_names(text: str) -> list[str]:
    names = text.split(",")
    for name in names:
        if not name:
            raise ValueError("--arms has an empty arm name")
    for name in names:
        if names.count(name) > 1:
            raise ValueError(f"--arms names {name!r} more than once")
    return names


def _load_case(name: str) -> Case:
    if not re.fullmatch(SAFE_NAME, name):
        raise ValueError(f"the case name is not safe: {name!r}")
    return load_case(CASES_DIR / f"{name}{CASE_FILE_SUFFIX}")


def _tests_root() -> Path:
    value = os.environ.get(HIDDEN_TESTS_ENV)
    if not value:
        raise ValueError(f"{HIDDEN_TESTS_ENV} is not set")
    root = Path(value)
    if not root.is_dir():
        raise ValueError(f"{HIDDEN_TESTS_ENV} is not a folder")
    return root


def _run_line(record: RunResult) -> str:
    grade: Any = (record.details or {}).get("grade") or {}
    outcome = grade.get("outcome", "none")
    counts = grade.get("counts")
    if isinstance(counts, dict):
        tests = "/".join(
            str(counts.get(key, 0)) for key in ("passed", "failed", "skipped", "flaky")
        )
    else:
        tests = "none"
    passed = "none" if record.passed is None else str(record.passed).lower()
    return (
        f"{record.run_id}  passed={passed}  outcome={outcome}  tests={tests}  "
        f"valid={str(record.valid).lower()}  cost=${record.cost_usd:.2f}"
    )


def _print_summary(names: list[str], stats: dict[str, _Stats]) -> None:
    for name in names:
        s = stats[name]
        line = f"{name}: {s.passed} of {s.recorded} passed"
        if s.raised:
            line += f", {s.raised} raised"
        print(line, flush=True)


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit as exit_:
        return exit_.code if isinstance(exit_.code, int) else EXIT_USAGE

    try:
        repeats = _parse_repeats(args.repeats)
        names = _parse_arm_names(args.arms)
        case = _load_case(args.case)
        arms: list[Arm] = [load_arm(name, ARMS_DIR) for name in names]
        preamble = load_preamble()
        tests_root = _tests_root()
    except (ValueError, CaseFileError, ArmError, PreambleError) as error:
        return _fail(f"backstage-evals: {error}")

    total = len(arms) * repeats
    print(
        f"{total} runs: {repeats} repeats of {len(arms)} arms, "
        f"repeat by repeat, arms in the order {', '.join(names)}",
        flush=True,
    )
    if total > MAX_RUNS_WITHOUT_YES and not args.yes:
        return _fail(
            f"backstage-evals: {total} runs is more than {MAX_RUNS_WITHOUT_YES}; "
            "a real run costs agent tokens. Nothing was run. Add --yes to go on."
        )

    stats = {name: _Stats() for name in names}
    exit_code = 0
    try:
        for repeat in range(1, repeats + 1):
            for arm in arms:
                try:
                    record = run_one(
                        case,
                        arm,
                        repeat,
                        tests_root=tests_root,
                        preamble=preamble,
                        keep=args.keep,
                    )
                except GradeError as error:
                    stats[arm.name].raised += 1
                    print(
                        f"{arm.name} r{repeat}: GradeError: {error}; stopping",
                        file=sys.stderr,
                    )
                    _print_summary(names, stats)
                    return EXIT_ERROR
                except KeyboardInterrupt:
                    raise
                except Exception as error:
                    # ClaudeResultError, FileExistsError and anything else.
                    stats[arm.name].raised += 1
                    exit_code = EXIT_ERROR
                    kind = (
                        "ClaudeResultError"
                        if isinstance(error, ClaudeResultError)
                        else type(error).__name__
                    )
                    print(f"{arm.name} r{repeat}: {kind}: {error}", file=sys.stderr)
                    continue
                stats[arm.name].recorded += 1
                if record.passed is True:
                    stats[arm.name].passed += 1
                print(_run_line(record), flush=True)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        _print_summary(names, stats)
        return EXIT_INTERRUPTED

    _print_summary(names, stats)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
