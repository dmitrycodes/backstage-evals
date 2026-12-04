"""Run one case under one arm, once, and record the result.

Every piece used here exists on its own in another module. This one puts them
in order. It has no command line and no loop over repeats or arms.
"""

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backstage_evals.agent import AgentSettings, run_agent
from backstage_evals.arm import Arm
from backstage_evals.case import Case
from backstage_evals.claude_result import claude_result
from backstage_evals.graded_copy import (
    CASES_FOLDER,
    GradeError,
    find_test_files,
    prepare_graded_copy,
)
from backstage_evals.hidden_tests import (
    WITHHELD_ENV,
    GradeResult,
    GradeSettings,
    check_setup,
    run_hidden_tests,
)
from backstage_evals.patch import PatchError, extract_patch, head_commit
from backstage_evals.preamble import Preamble
from backstage_evals.result import RAW_RESULTS_DIR, RunResult, write_result
from backstage_evals.workdir import RUNS_DIR, prepare_run_dir, remove_run_dir

TIME_FORMAT = "%Y%m%dT%H%M%SZ"
GRADED_SUFFIX = ".graded"
COUNT_KEYS = ("passed", "failed", "skipped", "flaky")


def _grade_details(
    outcome: str, error: str | None, result: GradeResult | None = None
) -> dict[str, Any]:
    tests = list(result.tests) if result else []
    return {
        "outcome": outcome,
        "counts": {key: sum(t.status == key for t in tests) for key in COUNT_KEYS},
        "duration_ms": result.duration_ms if result else 0,
        "tests": [
            {"file": t.file, "title": t.title, "status": t.status} for t in tests
        ],
        "log_tail": result.log_tail if result else "",
        "error": error,
    }


def _remove(path: Path, runs_dir: Path) -> None:
    if os.path.lexists(path):
        remove_run_dir(path, runs_dir=runs_dir)


def run_one(
    case: Case,
    arm: Arm,
    repeat: int,
    *,
    tests_root: Path,
    preamble: Preamble,
    runs_dir: Path = RUNS_DIR,
    results_dir: Path = RAW_RESULTS_DIR,
    agent_settings: AgentSettings | None = None,
    grade_settings: GradeSettings | None = None,
    source: str | Path | None = None,
    keep: bool = False,
) -> RunResult:
    """Run `case` under `arm` once, grade the work and write the record.

    `repeat` counts from 1. The record is written to
    `results_dir/<run_id>.json` and the agent's patch to
    `results_dir/<run_id>.patch`; the record is returned. The record holds
    the names of hidden tests in `details`, so it must never be committed.

    Raises ValueError for a `repeat` below 1 and FileExistsError if the
    record or the patch exists. The setup is checked before the agent starts,
    so a mistake there costs no agent run; the error is raised, the run folder
    is removed and nothing is written. A ClaudeResultError is raised after the
    folders are removed, with the patch kept. A GradeError after the agent ran
    writes a record with `passed` None and `grade.outcome` "not_graded", and is
    raised again. Unless `keep` is true both folders are removed on every path,
    an interruption included.
    """
    if repeat < 1:
        raise ValueError(f"repeat counts from 1, got {repeat}")
    grade_settings = grade_settings or GradeSettings()
    now = datetime.now(UTC).strftime(TIME_FORMAT)
    run_id = f"{case.name}.{arm.name}.r{repeat}.{now}"
    run_dir = runs_dir / run_id
    graded_dir = runs_dir / f"{run_id}{GRADED_SUFFIX}"
    record_path = results_dir / f"{run_id}.json"
    patch_path = results_dir / f"{run_id}.patch"

    ready = False
    try:
        for path in (record_path, patch_path):
            if os.path.lexists(path):
                raise FileExistsError(f"already exists, not overwriting: {path}")
        find_test_files(tests_root / CASES_FOLDER / case.hidden_tests)
        prepare_run_dir(case, arm, run_dir, source)
        env = {k: v for k, v in os.environ.items() if k not in WITHHELD_ENV}
        check_setup(run_dir, grade_settings, env)
        base = head_commit(run_dir)
        ready = True

        output = run_agent(preamble.apply(case.prompt), run_dir, agent_settings)

        patch: bytes | None
        grade: dict[str, Any] | None = None
        try:
            patch = extract_patch(run_dir, base)
        except PatchError as error:
            patch = None
            grade = _grade_details("patch_failed", str(error))
        else:
            results_dir.mkdir(parents=True, exist_ok=True)
            with patch_path.open("xb") as file:
                file.write(patch)

        mapped = claude_result(
            output, run_id=run_id, case=case.name, arm=arm.name, repeat=repeat
        )

        passed: bool | None = False
        failure: GradeError | None = None
        if patch is not None:
            try:
                graded = prepare_graded_copy(
                    case, arm, patch, tests_root, graded_dir, source
                )
                graded_result = run_hidden_tests(graded, grade_settings)
            except PatchError as error:
                grade = _grade_details("patch_failed", str(error))
            except GradeError as error:
                failure = error
                passed = None
                grade = _grade_details("not_graded", str(error))
            else:
                passed = graded_result.passed
                grade = _grade_details(graded_result.outcome, None, graded_result)
        if grade is None:  # not reachable: no patch means grade is set above
            raise RuntimeError("no grade was recorded")

        details = dict(mapped.details or {})
        details.update(
            preamble_sha256=preamble.sha256,
            patch_bytes=len(patch) if patch is not None else 0,
            grade=grade,
        )
        record = mapped.model_copy(update={"passed": passed, "details": details})
        write_result(record, results_dir)
        if failure is not None:
            raise failure
        return record
    finally:
        if not (keep and ready):
            _remove(run_dir, runs_dir)
            _remove(graded_dir, runs_dir)
