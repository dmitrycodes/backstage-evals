import json
import os
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from backstage_evals.graded_copy import GradedCopy, GradeError
from backstage_evals.hidden_tests import (
    GradeResult,
    GradeSettings,
    TestOutcome,
    run_hidden_tests,
)

FILES = ("one.test.ts", "sub/two.test.ts")

# A fake command: records how it was called, then does what its folder says.
FAKE = f"""#!{sys.executable}
import json, os, shutil, subprocess, sys, time
from pathlib import Path

here = Path(__file__).parent
name = Path(__file__).name
(here / (name + ".call.json")).write_text(json.dumps({{
    "args": sys.argv[1:],
    "cwd": os.getcwd(),
    "env": dict(os.environ),
}}))
mode_file = here / (name + ".mode")
mode = mode_file.read_text() if mode_file.exists() else ""
if mode.startswith("child"):
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"], stdout=sys.stdout
    )
    (here / "child.pid").write_text(str(child.pid))
if mode.endswith("hang"):
    time.sleep(60)
if mode == "fail":
    print("x" * 5000 + "THE END")
    sys.exit(3)
if mode == "noisy":
    print("y" * 5000 + "THE END")
report = here / (name + ".report")
out = os.environ.get("PLAYWRIGHT_JSON_OUTPUT_NAME")
if out and report.exists():
    shutil.copy(report, out)
"""


def spec(title: str, status: str = "expected", file: str = "one.test.ts") -> dict:
    return {
        "title": title,
        "file": file,
        "ok": status in ("expected", "skipped"),
        "tests": [{"status": status, "results": [{"status": "passed"}]}],
    }


def report(*suites: dict, errors: list | None = None) -> str:
    return json.dumps({"stats": {}, "errors": errors or [], "suites": list(suites)})


def suite(file: str, *specs: dict, suites: list | None = None) -> dict:
    return {"file": file, "specs": list(specs), "suites": suites or []}


def full_report() -> str:
    return report(
        suite("one.test.ts", spec("a")),
        suite("sub/two.test.ts", spec("b", file="sub/two.test.ts")),
    )


@pytest.fixture
def fakes(tmp_path: Path) -> Path:
    folder = tmp_path / "fakes"
    folder.mkdir()
    for name in ("install", "test", "node"):
        path = folder / name
        path.write_text(FAKE)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    (folder / "test.report").write_text(full_report())
    return folder


@pytest.fixture
def graded(tmp_path: Path) -> GradedCopy:
    copy = tmp_path / "copy"
    copy.mkdir()
    return GradedCopy(path=copy, test_files=FILES)


@pytest.fixture
def settings(fakes: Path) -> GradeSettings:
    return GradeSettings(
        install=(str(fakes / "install"), "--immutable"),
        test=(str(fakes / "test"), "test"),
        node=str(fakes / "node"),
        ports=(),
        install_timeout_seconds=10,
        test_timeout_seconds=10,
    )


def call(fakes: Path, name: str) -> dict:
    return json.loads((fakes / f"{name}.call.json").read_text())


def run_with_report(graded, settings, fakes, text: str | None) -> GradeResult:
    path = fakes / "test.report"
    if text is None:
        path.unlink()
    else:
        path.write_text(text)
    return run_hidden_tests(graded, settings)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pid: int) -> bool:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if not alive(pid):
            return True
        time.sleep(0.05)
    return False


def warm_up(fake: Path) -> None:
    """Run a fake once, so that its first start is not part of a timed run.

    The first start of a freshly written executable can take over half a second
    on macOS, more than the timeouts the tests below set.
    """
    subprocess.run([str(fake)], check=True, stdout=subprocess.DEVNULL)


def child_pid(fakes: Path) -> int:
    """The pid the fake wrote; wait for it, so `gone` is never asked about nothing."""
    path = fakes / "child.pid"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            return int(path.read_text())
        except FileNotFoundError, ValueError:  # not written yet, or half written
            time.sleep(0.05)
    pytest.fail("the fake command never wrote child.pid")


def test_defaults():
    settings = GradeSettings()
    assert settings.install == ("yarn", "install", "--immutable")
    assert settings.test == ("yarn", "playwright", "test")
    assert settings.node == "node"
    assert settings.ports == (3000, 7007)
    assert settings.install_timeout_seconds == 600
    assert settings.test_timeout_seconds == 900


def test_commands_arguments_cwd_and_report_path(graded, settings, fakes):
    result = run_hidden_tests(graded, settings)

    assert result.outcome == "passed"
    assert call(fakes, "install")["args"] == ["--immutable"]
    assert call(fakes, "install")["cwd"] == str(graded.path.resolve())
    test_call = call(fakes, "test")
    assert test_call["args"] == ["test", "--reporter=json", *FILES]
    assert test_call["cwd"] == str(graded.path.resolve())
    report_path = Path(test_call["env"]["PLAYWRIGHT_JSON_OUTPUT_NAME"])
    assert not report_path.is_relative_to(graded.path.resolve())
    assert not report_path.parent.exists()
    assert not (fakes / "test.call.json").is_relative_to(graded.path)
    assert list(graded.path.iterdir()) == []


def test_ci_is_not_passed_and_the_callers_environment_is_unchanged(
    graded, settings, fakes, monkeypatch
):
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("MADE_UP_VARIABLE", "kept")
    before = dict(os.environ)

    run_hidden_tests(graded, settings)

    for name in ("install", "test"):
        env = call(fakes, name)["env"]
        assert "CI" not in env
        assert env["MADE_UP_VARIABLE"] == "kept"
    assert dict(os.environ) == before


def test_passed(graded, settings, fakes):
    result = run_with_report(graded, settings, fakes, full_report())
    assert result.outcome == "passed"
    assert result.passed is True
    assert result.tests == (
        TestOutcome("one.test.ts", "a", "passed"),
        TestOutcome("sub/two.test.ts", "b", "passed"),
    )
    assert result.log_tail == ""
    assert result.duration_ms >= 0


@pytest.mark.parametrize(
    ("raw", "status"),
    [("unexpected", "failed"), ("skipped", "skipped"), ("flaky", "flaky")],
)
def test_one_test_not_passed(graded, settings, fakes, raw, status):
    text = report(
        suite("one.test.ts", spec("a", raw)),
        suite("sub/two.test.ts", spec("b", file="sub/two.test.ts")),
    )
    result = run_with_report(graded, settings, fakes, text)
    assert result.outcome == "tests_failed"
    assert result.passed is False
    assert result.tests[0] == TestOutcome("one.test.ts", "a", status)
    assert result.tests[1].status == "passed"


def test_a_path_with_no_test(graded, settings, fakes):
    text = report(suite("one.test.ts", spec("a")))
    result = run_with_report(graded, settings, fakes, text)
    assert result.outcome == "tests_failed"
    assert result.passed is False
    assert len(result.tests) == 1


def test_errors_not_empty(graded, settings, fakes):
    text = report(
        suite("one.test.ts", spec("a")),
        suite("sub/two.test.ts", spec("b", file="sub/two.test.ts")),
        errors=[{"message": "made up"}],
    )
    result = run_with_report(graded, settings, fakes, text)
    assert result.outcome == "tests_failed"
    assert len(result.tests) == 2


def test_report_with_no_tests(graded, settings, fakes):
    result = run_with_report(graded, settings, fakes, report())
    assert result.outcome == "no_result"
    assert result.passed is False
    assert result.tests == ()


def test_no_report_file(graded, settings, fakes):
    result = run_with_report(graded, settings, fakes, None)
    assert result.outcome == "no_result"
    assert result.tests == ()


def test_report_that_is_not_json(graded, settings, fakes):
    result = run_with_report(graded, settings, fakes, "not json {")
    assert result.outcome == "no_result"
    assert result.tests == ()


def test_report_that_is_json_but_not_an_object(graded, settings, fakes):
    result = run_with_report(graded, settings, fakes, "[1, 2]")
    assert result.outcome == "no_result"


def test_tests_nested_two_levels_deep(graded, settings, fakes):
    inner = suite("one.test.ts", spec("deep", "unexpected"))
    middle = suite("one.test.ts", spec("middle"), suites=[inner])
    outer = suite("one.test.ts", suites=[middle])
    text = report(outer, suite("sub/two.test.ts", spec("b", file="sub/two.test.ts")))
    result = run_with_report(graded, settings, fakes, text)
    assert result.outcome == "tests_failed"
    assert [(t.title, t.status) for t in result.tests] == [
        ("middle", "passed"),
        ("deep", "failed"),
        ("b", "passed"),
    ]


def test_nested_tests_all_passed(graded, settings, fakes):
    inner = suite("sub/two.test.ts", spec("deep", file="sub/two.test.ts"))
    outer = suite("sub/two.test.ts", suites=[inner])
    text = report(suite("one.test.ts", spec("a")), outer)
    result = run_with_report(graded, settings, fakes, text)
    assert result.outcome == "passed"
    assert len(result.tests) == 2


def test_install_exits_non_zero(graded, settings, fakes):
    (fakes / "install.mode").write_text("fail")
    result = run_hidden_tests(graded, settings)
    assert result.outcome == "install_failed"
    assert result.passed is False
    assert result.tests == ()
    assert result.log_tail.endswith("THE END\n")
    assert not (fakes / "test.call.json").exists()


def test_install_times_out(graded, settings, fakes):
    warm_up(fakes / "install")
    (fakes / "install.mode").write_text("child-hang")
    quick = GradeSettings(**{**settings.__dict__, "install_timeout_seconds": 1.5})
    result = run_hidden_tests(graded, quick)
    assert result.outcome == "install_failed"
    assert not (fakes / "test.call.json").exists()
    assert gone(child_pid(fakes))


def test_test_run_times_out_and_leaves_no_child(graded, settings, fakes):
    warm_up(fakes / "test")
    (fakes / "test.mode").write_text("child-hang")
    quick = GradeSettings(**{**settings.__dict__, "test_timeout_seconds": 1.5})
    result = run_hidden_tests(graded, quick)
    assert result.outcome == "timeout"
    assert result.passed is False
    assert result.tests == ()
    assert gone(child_pid(fakes))


def test_background_child_is_killed_when_the_command_ends(graded, settings, fakes):
    (fakes / "test.mode").write_text("child")
    result = run_hidden_tests(graded, settings)
    assert result.outcome == "passed"
    assert gone(child_pid(fakes))


def test_missing_program_for_install(graded, settings, fakes):
    missing = GradeSettings(
        **{**settings.__dict__, "install": (str(fakes / "does-not-exist"),)}
    )
    with pytest.raises(GradeError, match="does-not-exist") as exc:
        run_hidden_tests(graded, missing)
    assert exc.value.path == graded.path


def test_missing_program_for_test(graded, settings, fakes):
    missing = GradeSettings(
        **{**settings.__dict__, "test": (str(fakes / "does-not-exist"),)}
    )
    with pytest.raises(GradeError, match="does-not-exist"):
        run_hidden_tests(graded, missing)


def test_log_tail_holds_the_end_and_is_bounded(graded, settings, fakes):
    (fakes / "test.mode").write_text("noisy")
    result = run_with_report(graded, settings, fakes, report())
    assert result.outcome == "no_result"
    assert len(result.log_tail) == 4000
    assert result.log_tail.endswith("THE END\n")
    assert set(result.log_tail[:-8]) == {"y"}


def test_log_tail_is_empty_when_passed(graded, settings, fakes):
    (fakes / "test.mode").write_text("noisy")
    assert run_hidden_tests(graded, settings).log_tail == ""


def test_log_tail_of_a_failed_install_is_short_enough(graded, settings, fakes):
    (fakes / "install.mode").write_text("fail")
    assert len(run_hidden_tests(graded, settings).log_tail) == 4000


@pytest.mark.parametrize("content", ["v1.2.3\n", "1.2.3", " v1.2.3 \n"])
def test_nvmrc_that_matches_is_accepted(graded, settings, fakes, content):
    (graded.path / ".nvmrc").write_text(content)
    (fakes / "node").write_text("#!/bin/sh\necho v1.2.3\n")
    result = run_hidden_tests(graded, settings)
    assert result.outcome == "passed"


def test_nvmrc_that_differs_raises_and_runs_nothing(graded, settings, fakes):
    (graded.path / ".nvmrc").write_text("v9.9.9\n")
    (fakes / "node").write_text("#!/bin/sh\necho v1.2.3\n")
    with pytest.raises(GradeError, match="9.9.9") as exc:
        run_hidden_tests(graded, settings)
    assert exc.value.path == graded.path / ".nvmrc"
    assert not (fakes / "install.call.json").exists()
    assert not (fakes / "test.call.json").exists()


def test_node_is_not_run_without_nvmrc(graded, settings, fakes):
    (fakes / "node").write_text("#!/bin/sh\nexit 1\n")
    assert run_hidden_tests(graded, settings).outcome == "passed"


def test_port_in_use_raises_and_runs_nothing(graded, settings, fakes):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        busy = GradeSettings(**{**settings.__dict__, "ports": (port,)})
        with pytest.raises(GradeError, match=str(port)) as exc:
            run_hidden_tests(graded, busy)
    assert exc.value.path == graded.path
    assert not (fakes / "install.call.json").exists()
    assert not (fakes / "test.call.json").exists()


def test_a_free_port_is_accepted(graded, settings):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    free = GradeSettings(**{**settings.__dict__, "ports": (port,)})
    assert run_hidden_tests(graded, free).outcome == "passed"
