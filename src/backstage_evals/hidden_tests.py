"""Run the hidden tests in a graded copy and turn the report into a result."""

import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from backstage_evals.agent import kill_group
from backstage_evals.graded_copy import GradedCopy, GradeError

LOG_TAIL_CHARS = 4000
NVMRC = ".nvmrc"
REPORT_ENV = "PLAYWRIGHT_JSON_OUTPUT_NAME"
WITHHELD_ENV = ("CI",)
NODE_VERSION_TIMEOUT_SECONDS = 30
PORT_RELEASE_SECONDS = 3

Outcome = Literal["passed", "tests_failed", "no_result", "install_failed", "timeout"]
TestStatus = Literal["passed", "failed", "skipped", "flaky"]

_STATUS = {
    "expected": "passed",
    "unexpected": "failed",
    "skipped": "skipped",
    "flaky": "flaky",
}


@dataclass(frozen=True)
class GradeSettings:
    install: tuple[str, ...] = ("yarn", "install", "--immutable")
    test: tuple[str, ...] = ("yarn", "playwright", "test")
    # The command used to read the Node version.
    node: str = "node"
    # The ports the application uses. They must be free.
    ports: tuple[int, ...] = (3000, 7007)
    install_timeout_seconds: float = 600
    test_timeout_seconds: float = 900


@dataclass(frozen=True)
class TestOutcome:
    __test__ = False  # not a pytest class

    file: str
    title: str
    status: TestStatus


@dataclass(frozen=True)
class GradeResult:
    """What grading produced. Nothing here is written to a file."""

    outcome: Outcome
    passed: bool  # true only when outcome is "passed"
    tests: tuple[TestOutcome, ...]  # empty when there was no usable report
    duration_ms: int  # wall-clock time of the install and test steps together
    log_tail: str  # end of the failed step's output; empty when passed


@dataclass
class _Command:
    exit_code: int | None  # None after a timeout
    timed_out: bool
    output: str  # combined standard output and standard error
    proc: subprocess.Popen


def _run(
    args: tuple[str, ...],
    cwd: Path,
    env: dict[str, str],
    timeout: float,
) -> _Command:
    """Run args in its own process group; kill the whole group when it ends.

    Raises GradeError if the program cannot be started.
    """
    try:
        proc = subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as exc:
        raise GradeError(cwd, f"could not start {args[0]!r}: {exc}") from exc

    keep = LOG_TAIL_CHARS * 4  # bytes, enough for the last characters
    tail = bytearray()

    def read() -> None:
        while chunk := proc.stdout.read1(65536):
            tail.extend(chunk)
            del tail[:-keep]

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    exit_code: int | None = None
    timed_out = False
    try:
        exit_code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        # Also stops anything the command left running.
        kill_group(proc)
        proc.wait()
        reader.join(timeout=5)
        proc.stdout.close()
    return _Command(
        exit_code, timed_out, bytes(tail).decode("utf-8", errors="replace"), proc
    )


def _listening(port: int) -> bool:
    for host, family in (("127.0.0.1", socket.AF_INET), ("::1", socket.AF_INET6)):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                sock.settimeout(1)
                if sock.connect_ex((host, port)) == 0:
                    return True
        except OSError:
            continue
    return False


def _busy_ports(ports: tuple[int, ...]) -> list[int]:
    return [port for port in ports if _listening(port)]


def _wait_for_free(ports: tuple[int, ...]) -> list[int]:
    deadline = time.monotonic() + PORT_RELEASE_SECONDS
    busy = _busy_ports(ports)
    while busy and time.monotonic() < deadline:
        time.sleep(0.1)
        busy = _busy_ports(ports)
    return busy


def _check_setup(graded: GradedCopy, settings: GradeSettings, env: dict) -> None:
    nvmrc = graded.path / NVMRC
    if nvmrc.is_file():
        wanted = nvmrc.read_text().strip().removeprefix("v").strip()
        ran = _run(
            (settings.node, "--version"),
            graded.path,
            env,
            NODE_VERSION_TIMEOUT_SECONDS,
        )
        active = ran.output.strip().removeprefix("v").strip()
        if ran.exit_code != 0 or active != wanted:
            raise GradeError(
                nvmrc,
                f"asks for Node {wanted!r} but {settings.node} --version gave "
                f"{ran.output.strip()!r}; activate the right Node first",
            )
    busy = _busy_ports(settings.ports)
    if busy:
        raise GradeError(
            graded.path,
            f"port {', '.join(map(str, busy))} already in use; the tests would "
            "run against somebody else's application",
        )


def _collect(suite: Any, found: list[TestOutcome]) -> None:
    if not isinstance(suite, dict):
        return
    for spec in suite.get("specs") or []:
        if not isinstance(spec, dict):
            continue
        file = spec.get("file", suite.get("file", ""))
        title = spec.get("title", "")
        for test in spec.get("tests") or []:
            raw = test.get("status") if isinstance(test, dict) else None
            found.append(TestOutcome(str(file), str(title), _STATUS.get(raw, "failed")))
    for child in suite.get("suites") or []:
        _collect(child, found)


def _read_report(path: Path) -> tuple[dict[str, Any], list[TestOutcome]] | None:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    if not isinstance(report, dict):
        return None
    found: list[TestOutcome] = []
    for suite in report.get("suites") or []:
        _collect(suite, found)
    return report, found


def _judge(graded: GradedCopy, report: dict[str, Any], tests: list[TestOutcome]):
    if not tests:
        return "no_result"
    files = {test.file for test in tests}
    if (
        report.get("errors")
        or any(path not in files for path in graded.test_files)
        or any(test.status != "passed" for test in tests)
    ):
        return "tests_failed"
    return "passed"


def run_hidden_tests(
    graded: GradedCopy, settings: GradeSettings | None = None
) -> GradeResult:
    """Install in the copy, run the hidden tests there and read the report.

    Does not build the copy, remove it or write the result to a file; the
    caller removes the copy, which holds a full node_modules.

    Raises GradeError for a mistake in the setup: a .nvmrc that differs from the
    active Node, a port in use, or a program that cannot be started.
    """
    settings = settings or GradeSettings()
    env = {k: v for k, v in os.environ.items() if k not in WITHHELD_ENV}
    _check_setup(graded, settings, env)

    start = time.monotonic()

    def result(outcome: Outcome, tests=(), log: str = "") -> GradeResult:
        return GradeResult(
            outcome=outcome,
            passed=outcome == "passed",
            tests=tuple(tests),
            duration_ms=int((time.monotonic() - start) * 1000),
            log_tail=log[-LOG_TAIL_CHARS:] if outcome != "passed" else "",
        )

    install = _run(settings.install, graded.path, env, settings.install_timeout_seconds)
    if install.timed_out or install.exit_code != 0:
        return result("install_failed", log=install.output)

    report_dir = Path(tempfile.mkdtemp(prefix="hidden-tests-report-"))
    run: _Command | None = None
    try:
        report_path = report_dir / "report.json"
        run = _run(
            (*settings.test, "--reporter=json", *graded.test_files),
            graded.path,
            {**env, REPORT_ENV: str(report_path)},
            settings.test_timeout_seconds,
        )
        read = None if run.timed_out else _read_report(report_path)
    finally:
        shutil.rmtree(report_dir, ignore_errors=True)
        if run is not None and _wait_for_free(settings.ports):
            try:
                os.killpg(run.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            _wait_for_free(settings.ports)

    if run.timed_out:
        return result("timeout", log=run.output)
    if read is None:
        return result("no_result", log=run.output)
    report, tests = read
    outcome = _judge(graded, report, tests)
    return result(outcome, tests, run.output)
