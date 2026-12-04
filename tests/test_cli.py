from datetime import UTC, datetime
from pathlib import Path

import pytest

from backstage_evals import cli
from backstage_evals.claude_result import ClaudeResultError
from backstage_evals.graded_copy import GradeError
from backstage_evals.result import RunResult, Tokens

ROOT = Path(__file__).resolve().parent.parent
CASE = "no-manual-registration"
ARM_A = "agents-phase-0"
ARM_B = "agents-after-pr-13"
SECRET_LOG = "MADE-UP-LOG-TAIL"
SECRET_TITLE = "made-up hidden test title"
FINAL_MESSAGE = "made-up final message of the agent"


@pytest.fixture(autouse=True)
def _in_repo(monkeypatch, tmp_path):
    monkeypatch.chdir(ROOT)
    tests_root = tmp_path / "hidden"
    tests_root.mkdir()
    monkeypatch.setenv("HIDDEN_TESTS_ROOT", str(tests_root))
    return tests_root


def make_record(
    arm,
    repeat,
    *,
    passed=True,
    valid=True,
    outcome="passed",
    cost=1.234,
    counts=None,
    with_grade=True,
):
    grade = {
        "outcome": outcome,
        "counts": counts
        if counts is not None
        else {"passed": 3, "failed": 1, "skipped": 0, "flaky": 2},
        "tests": [{"file": "f.spec.ts", "title": SECRET_TITLE, "status": "passed"}],
        "log_tail": SECRET_LOG,
        "error": None,
    }
    return RunResult(
        schema_version=1,
        run_id=f"{CASE}.{arm}.r{repeat}.20260102T030405Z",
        agent_role="coder",
        runner="claude-code",
        model="made-up-model",
        case=CASE,
        arm=arm,
        repeat=repeat,
        started_at=datetime(2026, 1, 2, tzinfo=UTC),
        duration_ms=1,
        turns=1,
        tokens=Tokens(input=1, cache_creation=0, cache_read=0, output=1),
        subtype="success",
        stop_reason=None,
        terminal_reason=None,
        permission_denials=0,
        cost_usd=cost,
        valid=valid,
        invalid_reason=None if valid else "timeout",
        passed=passed,
        details={"grade": grade, "final_message": FINAL_MESSAGE}
        if with_grade
        else None,
    )


class Fake:
    """Replaces run_one: records calls, returns or raises what it is told."""

    def __init__(self, behaviour=None):
        self.calls = []
        self.behaviour = behaviour or {}

    def __call__(self, case, arm, repeat, **kwargs):
        self.calls.append((case, arm, repeat, kwargs))
        what = self.behaviour.get((arm.name, repeat))
        if isinstance(what, BaseException):
            raise what
        return what or make_record(arm.name, repeat)


@pytest.fixture
def fake(monkeypatch):
    fake = Fake()
    monkeypatch.setattr(cli, "run_one", fake)
    return fake


def run_cli(*args):
    return cli.main(["run", *args])


def test_runs_are_interleaved_by_repeat(fake, _in_repo, capsys):
    code = run_cli("--case", CASE, "--arms", f"{ARM_A},{ARM_B}", "--repeats", "3")
    assert code == 0
    assert [(c[1].name, c[2]) for c in fake.calls] == [
        (ARM_A, 1),
        (ARM_B, 1),
        (ARM_A, 2),
        (ARM_B, 2),
        (ARM_A, 3),
        (ARM_B, 3),
    ]
    for case, _arm, _repeat, kwargs in fake.calls:
        assert case.name == CASE
        assert kwargs["tests_root"] == _in_repo
        assert kwargs["preamble"] == cli.load_preamble()
        assert kwargs["keep"] is False
    assert capsys.readouterr().err == ""


def test_keep_is_passed(fake):
    assert run_cli("--case", CASE, "--arms", ARM_A, "--repeats", "1", "--keep") == 0
    assert fake.calls[0][3]["keep"] is True


def test_lines_per_run_and_per_arm(fake, capsys):
    fake.behaviour = {
        (ARM_A, 1): make_record(ARM_A, 1, passed=True, cost=0.5),
        (ARM_B, 1): make_record(ARM_B, 1, passed=False, outcome="failed"),
        (ARM_A, 2): make_record(ARM_A, 2, passed=None, outcome="not_graded", counts={}),
        (ARM_B, 2): make_record(
            ARM_B, 2, passed=False, valid=False, with_grade=False, cost=0
        ),
    }
    code = run_cli("--case", CASE, "--arms", f"{ARM_A},{ARM_B}", "--repeats", "2")
    assert code == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("4 runs")
    assert lines[1:] == [
        f"{CASE}.{ARM_A}.r1.20260102T030405Z  passed=true  outcome=passed  "
        "tests=3/1/0/2  valid=true  cost=$0.50",
        f"{CASE}.{ARM_B}.r1.20260102T030405Z  passed=false  outcome=failed  "
        "tests=3/1/0/2  valid=true  cost=$1.23",
        f"{CASE}.{ARM_A}.r2.20260102T030405Z  passed=none  outcome=not_graded  "
        "tests=0/0/0/0  valid=true  cost=$1.23",
        f"{CASE}.{ARM_B}.r2.20260102T030405Z  passed=false  outcome=none  "
        "tests=none  valid=false  cost=$0.00",
        f"{ARM_A}: 1 of 2 passed",
        f"{ARM_B}: 0 of 2 passed",
    ]


@pytest.mark.parametrize(
    "args",
    [
        ["--case", "no-such-case", "--arms", ARM_A, "--repeats", "1"],
        ["--case", "../cases/x", "--arms", ARM_A, "--repeats", "1"],
        ["--case", CASE, "--arms", "no-such-arm", "--repeats", "1"],
        ["--case", CASE, "--arms", f"{ARM_A},{ARM_A}", "--repeats", "1"],
        ["--case", CASE, "--arms", f"{ARM_A},", "--repeats", "1"],
        ["--case", CASE, "--arms", "", "--repeats", "1"],
        ["--case", CASE, "--arms", ARM_A, "--repeats", "0"],
        ["--case", CASE, "--arms", ARM_A, "--repeats", "many"],
        ["--case", CASE, "--arms", ARM_A, "--repeats", "-1"],
    ],
)
def test_bad_input_exits_2_and_runs_nothing(fake, capsys, args):
    assert run_cli(*args) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1
    assert fake.calls == []


@pytest.mark.parametrize("missing", [True, False])
def test_bad_hidden_tests_root(fake, capsys, monkeypatch, tmp_path, missing):
    if missing:
        monkeypatch.delenv("HIDDEN_TESTS_ROOT")
    else:
        a_file = tmp_path / "file"
        a_file.write_text("x")
        monkeypatch.setenv("HIDDEN_TESTS_ROOT", str(a_file))
    assert run_cli("--case", CASE, "--arms", ARM_A, "--repeats", "1") == 2
    captured = capsys.readouterr()
    assert "HIDDEN_TESTS_ROOT" in captured.err
    assert captured.out == ""
    assert fake.calls == []


def test_cost_guard_stops_seven_runs_without_yes(fake, capsys):
    assert run_cli("--case", CASE, "--arms", ARM_A, "--repeats", "7") == 2
    assert "--yes" in capsys.readouterr().err
    assert fake.calls == []


def test_cost_guard_allows_seven_runs_with_yes(fake):
    assert run_cli("--case", CASE, "--arms", ARM_A, "--repeats", "7", "--yes") == 0
    assert len(fake.calls) == 7


def test_cost_guard_allows_six_runs_without_yes(fake):
    assert run_cli("--case", CASE, "--arms", f"{ARM_A},{ARM_B}", "--repeats", "3") == 0
    assert len(fake.calls) == 6


def test_grade_error_stops_the_batch(fake, capsys):
    fake.behaviour = {(ARM_B, 1): GradeError(Path("x"), "setup is broken")}
    code = run_cli("--case", CASE, "--arms", f"{ARM_A},{ARM_B}", "--repeats", "3")
    assert code == 1
    assert [(c[1].name, c[2]) for c in fake.calls] == [(ARM_A, 1), (ARM_B, 1)]
    captured = capsys.readouterr()
    assert f"{ARM_B} r1: GradeError: x: setup is broken" in captured.err
    assert captured.out.splitlines()[-2:] == [
        f"{ARM_A}: 1 of 1 passed",
        f"{ARM_B}: 0 of 0 passed, 1 raised",
    ]


def test_claude_result_error_is_printed_and_the_batch_goes_on(fake, capsys):
    fake.behaviour = {(ARM_A, 2): ClaudeResultError("num_turns: missing")}
    code = run_cli("--case", CASE, "--arms", ARM_A, "--repeats", "3")
    assert code == 1
    assert [c[2] for c in fake.calls] == [1, 2, 3]
    captured = capsys.readouterr()
    assert f"{ARM_A} r2: ClaudeResultError: num_turns: missing" in captured.err
    assert captured.out.splitlines()[-1] == f"{ARM_A}: 2 of 2 passed, 1 raised"


def test_other_errors_are_printed_and_the_batch_goes_on(fake, capsys):
    fake.behaviour = {(ARM_A, 1): FileExistsError("already there")}
    assert run_cli("--case", CASE, "--arms", ARM_A, "--repeats", "2") == 1
    assert len(fake.calls) == 2
    assert f"{ARM_A} r1: FileExistsError: already there" in capsys.readouterr().err


def test_keyboard_interrupt_prints_the_summary_and_exits_130(fake, capsys):
    fake.behaviour = {(ARM_B, 1): KeyboardInterrupt()}
    code = run_cli("--case", CASE, "--arms", f"{ARM_A},{ARM_B}", "--repeats", "3")
    assert code == 130
    assert len(fake.calls) == 2
    assert capsys.readouterr().out.splitlines()[-2:] == [
        f"{ARM_A}: 1 of 1 passed",
        f"{ARM_B}: 0 of 0 passed",
    ]


def test_nothing_printed_holds_details(fake, capsys):
    fake.behaviour = {(ARM_A, 2): ClaudeResultError("num_turns: missing")}
    run_cli("--case", CASE, "--arms", f"{ARM_A},{ARM_B}", "--repeats", "2")
    captured = capsys.readouterr()
    prompt_line = cli.load_case(Path("cases") / f"{CASE}.yaml").prompt.splitlines()[1]
    for text in (captured.out, captured.err):
        assert SECRET_LOG not in text
        assert SECRET_TITLE not in text
        assert FINAL_MESSAGE not in text
        assert prompt_line not in text


def test_help_exits_0(capsys):
    assert cli.main(["run", "--help"]) == 0
    assert "--repeats" in capsys.readouterr().out
