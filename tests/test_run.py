import hashlib
import json
import os
import socket
import stat
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backstage_evals import run as run_module
from backstage_evals.agent import AgentSettings
from backstage_evals.arm import Arm
from backstage_evals.case import Case
from backstage_evals.claude_result import ClaudeResultError
from backstage_evals.graded_copy import GradeError
from backstage_evals.hidden_tests import GradeSettings
from backstage_evals.patch import PatchError
from backstage_evals.preamble import Preamble
from backstage_evals.result import read_result
from backstage_evals.run import run_one

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Someone",
    "GIT_AUTHOR_EMAIL": "someone@example.com",
    "GIT_COMMITTER_NAME": "Someone",
    "GIT_COMMITTER_EMAIL": "someone@example.com",
}
HIDDEN = "made-up-tests"
MARKER = "MADE-UP-HIDDEN-CONTENT"
NODE = "20.1.0"
PREAMBLE = Preamble(
    "Made-up preamble.", hashlib.sha256(b"Made-up preamble.").hexdigest()
)
RUN_ID = "made-up.made-up-arm.r1.20260102T030405Z"

# The fake agent. FAKE_DIR holds what it is told to do and what it saw.
FAKE_AGENT = f"""#!{sys.executable}
import json, os, sys, time
from pathlib import Path

fake = Path(os.environ["FAKE_DIR"])
with (fake / "agent.calls").open("a") as file:
    file.write("called\\n")
(fake / "agent.stdin").write_text(sys.stdin.read())
mode = (fake / "agent.mode").read_text() if (fake / "agent.mode").exists() else "ok"
leaked = []
for current, dirs, files in os.walk("."):
    dirs[:] = [d for d in dirs if d != ".git"]
    for name in files:
        path = Path(current) / name
        if "{MARKER}" in path.read_text(errors="replace"):
            leaked.append(str(path))
(fake / "agent.leaked").write_text(json.dumps(leaked))
if mode == "hang":
    time.sleep(60)
with open("app.txt", "a") as file:
    file.write("changed by the agent\\n")
if mode == "nojson":
    print("this is not json")
elif mode == "badjson":
    print(json.dumps({{"modelUsage": 5}}))
else:
    print(json.dumps({{
        "subtype": "success",
        "num_turns": 2,
        "total_cost_usd": 0.25,
        "is_error": False,
        "permission_denials": [],
        "modelUsage": {{"made-up-model": {{
            "inputTokens": 10,
            "cacheCreationInputTokens": 20,
            "cacheReadInputTokens": 30,
            "outputTokens": 40,
        }}}},
    }}))
"""

FAKE_INSTALL = f"#!{sys.executable}\n"

FAKE_TEST = f"""#!{sys.executable}
import os, shutil
from pathlib import Path

fake = Path(os.environ["FAKE_DIR"])
(fake / "test.app").write_text(Path("app.txt").read_text())
(fake / "test.hidden").write_text(Path("a.test.ts").read_text())
shutil.copy(fake / "test.report", os.environ["PLAYWRIGHT_JSON_OUTPUT_NAME"])
"""

FAKE_NODE = f"""#!{sys.executable}
import os
from pathlib import Path

print((Path(os.environ["FAKE_DIR"]) / "node.version").read_text())
"""


def spec(title: str, status: str, file: str) -> dict:
    return {"title": title, "file": file, "tests": [{"status": status}]}


def report(first: str = "expected", second: str = "expected") -> str:
    return json.dumps(
        {
            "errors": [],
            "suites": [
                {"file": "a.test.ts", "specs": [spec("a", first, "a.test.ts")]},
                {
                    "file": "e2e/b.test.ts",
                    "specs": [spec("b", second, "e2e/b.test.ts")],
                },
            ],
        }
    )


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env={**os.environ, **GIT_ENV},
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def script(path: Path, text: str) -> str:
    write(path, text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


class Setup:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        self.fake = tmp_path / "fake"
        self.fake.mkdir()
        monkeypatch.setenv("FAKE_DIR", str(self.fake))
        write(self.fake / "test.report", report())
        write(self.fake / "node.version", f"v{NODE}")

        repo = tmp_path / "source"
        repo.mkdir()
        git(repo, "init", "--quiet", "--initial-branch", "main")
        write(repo / "app.txt", "one\n")
        write(repo / ".nvmrc", f"{NODE}\n")
        git(repo, "add", "--all")
        git(repo, "commit", "--quiet", "-m", "first")
        self.source = repo
        self.case = Case(
            name="made-up",
            prompt="Do the made-up thing.",
            repository="someone/made-up",
            starting_commit=git(repo, "rev-parse", "HEAD").strip(),
            hidden_tests=HIDDEN,
        )
        folder = tmp_path / "arms" / "made-up-arm"
        folder.mkdir(parents=True)
        self.arm = Arm("made-up-arm", folder, None)

        self.tests_root = tmp_path / "hidden"
        folder = self.tests_root / "cases" / HIDDEN
        write(folder / "a.test.ts", f"{MARKER} a\n")
        write(folder / "e2e" / "b.test.ts", f"{MARKER} b\n")

        self.runs = tmp_path / "runs"
        self.results = tmp_path / "results"
        bin = tmp_path / "bin"
        self.agent = AgentSettings(
            command=script(bin / "claude", FAKE_AGENT), timeout_seconds=30
        )
        self.grade = GradeSettings(
            install=(script(bin / "install", FAKE_INSTALL),),
            test=(script(bin / "test", FAKE_TEST),),
            node=script(bin / "node", FAKE_NODE),
            ports=(),
            install_timeout_seconds=30,
            test_timeout_seconds=30,
        )

    def run(self, **overrides) -> object:
        options = dict(
            tests_root=self.tests_root,
            preamble=PREAMBLE,
            runs_dir=self.runs,
            results_dir=self.results,
            agent_settings=self.agent,
            grade_settings=self.grade,
            source=self.source,
        )
        options.update(overrides)
        return run_one(self.case, self.arm, 1, **options)

    def set(self, name: str, text: str) -> None:
        write(self.fake / name, text)

    @property
    def agent_called(self) -> bool:
        return (self.fake / "agent.calls").exists()

    def left(self, folder: Path) -> list[str]:
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

    monkeypatch.setattr(run_module, "datetime", Fixed)
    return Setup(tmp_path, monkeypatch)


def grade_of(record) -> dict:
    return record.details["grade"]


def test_passing_run(setup: Setup):
    record = setup.run()

    assert record == read_result(setup.results / f"{RUN_ID}.json")
    assert record.run_id == RUN_ID
    assert record.valid is True
    assert record.passed is True
    assert (record.case, record.arm, record.repeat) == ("made-up", "made-up-arm", 1)
    assert record.tokens.output == 40

    patch = (setup.results / f"{RUN_ID}.patch").read_bytes()
    assert b"+changed by the agent" in patch
    assert set(record.details) == {
        "models",
        "denied_tools",
        "is_error",
        "api_error_status",
        "claude_duration_ms",
        "claude_duration_api_ms",
        "final_message",
        "final_message_chars",
        "session_id",
        "preamble_sha256",
        "patch_bytes",
        "grade",
    }
    assert record.details["preamble_sha256"] == PREAMBLE.sha256
    assert record.details["patch_bytes"] == len(patch)
    grade = grade_of(record)
    assert set(grade) == {
        "outcome",
        "counts",
        "duration_ms",
        "tests",
        "log_tail",
        "error",
    }
    assert grade["outcome"] == "passed"
    assert grade["counts"] == {"passed": 2, "failed": 0, "skipped": 0, "flaky": 0}
    assert isinstance(grade["duration_ms"], int)
    assert grade["tests"] == [
        {"file": "a.test.ts", "title": "a", "status": "passed"},
        {"file": "e2e/b.test.ts", "title": "b", "status": "passed"},
    ]
    assert grade["log_tail"] == ""
    assert grade["error"] is None
    json.dumps(record.details)  # plain JSON

    assert (setup.fake / "agent.stdin").read_text() == PREAMBLE.apply(setup.case.prompt)
    # Graded: the agent's change and the hidden tests were in the copy.
    assert "changed by the agent" in (setup.fake / "test.app").read_text()
    assert MARKER in (setup.fake / "test.hidden").read_text()
    assert setup.left(setup.runs) == []
    assert sorted(p.name for p in setup.results.iterdir()) == [
        f"{RUN_ID}.json",
        f"{RUN_ID}.patch",
    ]


def test_the_run_folder_never_holds_hidden_tests(setup: Setup):
    setup.run()

    assert json.loads((setup.fake / "agent.leaked").read_text()) == []


def test_failing_report(setup: Setup):
    setup.set("test.report", report(second="unexpected"))

    record = setup.run()

    assert record.valid is True
    assert record.passed is False
    assert grade_of(record)["outcome"] == "tests_failed"
    assert grade_of(record)["counts"] == {
        "passed": 1,
        "failed": 1,
        "skipped": 0,
        "flaky": 0,
    }


def test_skipped_test(setup: Setup):
    setup.set("test.report", report(first="skipped"))

    record = setup.run()

    assert record.passed is False
    assert grade_of(record)["outcome"] == "tests_failed"
    assert grade_of(record)["counts"]["skipped"] == 1


@pytest.mark.parametrize("mode", ["nojson", "hang"])
def test_agent_without_usable_output_is_still_graded(setup: Setup, mode: str):
    setup.set("agent.mode", mode)
    agent = AgentSettings(command=setup.agent.command, timeout_seconds=2)

    record = setup.run(agent_settings=agent)

    # The record is invalid with a reason, and the folder was graded anyway:
    # the report says the tests passed, so `passed` is true.
    assert record.valid is False
    assert record.invalid_reason
    assert record.passed is True
    assert grade_of(record)["outcome"] == "passed"
    assert (setup.fake / "test.app").exists()
    assert setup.left(setup.runs) == []
    assert (setup.results / f"{RUN_ID}.json").exists()


def test_a_run_with_no_output_takes_passed_from_the_grade(setup: Setup):
    setup.set("agent.mode", "nojson")
    setup.set("test.report", report(second="unexpected"))

    record = setup.run()

    assert record.valid is False
    assert record.passed is False
    assert grade_of(record)["outcome"] == "tests_failed"
    assert b"+changed by the agent" in (setup.results / f"{RUN_ID}.patch").read_bytes()


def test_repeat_below_one(setup: Setup):
    with pytest.raises(ValueError, match="repeat"):
        run_one(
            setup.case,
            setup.arm,
            0,
            tests_root=setup.tests_root,
            preamble=PREAMBLE,
            runs_dir=setup.runs,
            results_dir=setup.results,
            agent_settings=setup.agent,
            grade_settings=setup.grade,
            source=setup.source,
        )

    assert not setup.agent_called
    assert not setup.runs.exists()
    assert not setup.results.exists()


def busy_port() -> tuple[socket.socket, int]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    return sock, sock.getsockname()[1]


def test_hidden_tests_folder_missing(setup: Setup):
    setup.tests_root = setup.tests_root / "nowhere"

    with pytest.raises(GradeError, match="does not exist"):
        setup.run()

    assert not setup.agent_called
    assert setup.left(setup.runs) == []
    assert not setup.results.exists()


def test_ports_busy(setup: Setup):
    sock, port = busy_port()
    with sock:
        grade = GradeSettings(**{**setup.grade.__dict__, "ports": (port,)})
        with pytest.raises(GradeError, match="already in use"):
            setup.run(grade_settings=grade)

    assert not setup.agent_called
    assert setup.left(setup.runs) == []
    assert not setup.results.exists()


def test_wrong_node_version(setup: Setup):
    setup.set("node.version", "v18.0.0")

    with pytest.raises(GradeError, match="asks for Node"):
        setup.run()

    assert not setup.agent_called
    assert setup.left(setup.runs) == []
    assert not setup.results.exists()


@pytest.mark.parametrize("suffix", ["json", "patch"])
def test_existing_file(setup: Setup, suffix: str):
    write(setup.results / f"{RUN_ID}.{suffix}", "keep me")

    with pytest.raises(FileExistsError):
        setup.run()

    assert not setup.agent_called
    assert setup.left(setup.runs) == []
    assert (setup.results / f"{RUN_ID}.{suffix}").read_text() == "keep me"
    assert len(list(setup.results.iterdir())) == 1


def test_grade_error_after_the_agent_ran(setup: Setup, monkeypatch: pytest.MonkeyPatch):
    sock, port = busy_port()
    sock.close()  # the port is free until the agent has run
    late = socket.socket()
    late.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    real = run_module.run_agent

    def agent_then_busy(*args, **kwargs):
        output = real(*args, **kwargs)
        late.bind(("127.0.0.1", port))
        late.listen()
        return output

    monkeypatch.setattr(run_module, "run_agent", agent_then_busy)
    grade = GradeSettings(**{**setup.grade.__dict__, "ports": (port,)})

    try:
        with pytest.raises(GradeError, match="already in use"):
            setup.run(grade_settings=grade)
    finally:
        late.close()

    record = read_result(setup.results / f"{RUN_ID}.json")
    assert record.passed is None
    assert grade_of(record)["outcome"] == "not_graded"
    assert "already in use" in grade_of(record)["error"]
    assert grade_of(record)["counts"] == {
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "flaky": 0,
    }
    assert b"+changed by the agent" in (setup.results / f"{RUN_ID}.patch").read_bytes()
    assert setup.left(setup.runs) == []


def test_patch_that_cannot_be_taken(setup: Setup, monkeypatch: pytest.MonkeyPatch):
    def fail(run_dir, base):
        raise PatchError(run_dir, "made-up failure")

    monkeypatch.setattr(run_module, "extract_patch", fail)

    record = setup.run()

    assert record.passed is False
    assert grade_of(record)["outcome"] == "patch_failed"
    assert "made-up failure" in grade_of(record)["error"]
    assert record.details["patch_bytes"] == 0
    assert not (setup.results / f"{RUN_ID}.patch").exists()
    assert not (setup.fake / "test.app").exists()  # never graded
    assert setup.left(setup.runs) == []


def test_patch_that_cannot_be_applied(setup: Setup, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(run_module, "extract_patch", lambda run_dir, base: b"junk\n")

    record = setup.run()

    assert record.passed is False
    assert grade_of(record)["outcome"] == "patch_failed"
    assert grade_of(record)["error"]
    assert record.details["patch_bytes"] == 5
    assert (setup.results / f"{RUN_ID}.patch").read_bytes() == b"junk\n"
    assert setup.left(setup.runs) == []


def test_unusable_agent_json_raises_and_keeps_the_patch(setup: Setup):
    setup.set("agent.mode", "badjson")

    with pytest.raises(ClaudeResultError, match="modelUsage"):
        setup.run()

    assert b"+changed by the agent" in (setup.results / f"{RUN_ID}.patch").read_bytes()
    assert not (setup.results / f"{RUN_ID}.json").exists()
    assert setup.left(setup.runs) == []


def test_keep_leaves_both_folders(setup: Setup):
    setup.run(keep=True)

    assert setup.left(setup.runs) == [RUN_ID, f"{RUN_ID}.graded"]


def test_interruption_removes_the_folders(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(run_module, "run_agent", interrupted)

    with pytest.raises(KeyboardInterrupt):
        setup.run()

    assert setup.left(setup.runs) == []
    assert not setup.results.exists()
