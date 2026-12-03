import os
import stat
import sys
import tempfile
import time
from pathlib import Path

import pytest

from backstage_evals.agent import AgentSettings, run_agent

# A fake program. It records how it was started, then does what MODE says.
FAKE = f"""#!{sys.executable}
import json, os, sys, time
mode = os.environ.get("FAKE_MODE", "ok")
gh = os.environ.get("GH_CONFIG_DIR")
record = {{
    "argv": sys.argv[1:],
    "cwd": os.getcwd(),
    "stdin": sys.stdin.read(),
    "gh_config_dir": gh,
    "gh_empty": os.listdir(gh) == [] if gh else None,
    "has_gh_token": "GH_TOKEN" in os.environ,
    "has_github_token": "GITHUB_TOKEN" in os.environ,
    "other": os.environ.get("OTHER_VAR"),
}}
if mode == "ok":
    print(json.dumps(record))
elif mode == "fail":
    print("boom", file=sys.stderr)
    print("partial")
    sys.exit(3)
elif mode == "fail_json":
    print(json.dumps({{"subtype": "error_max_turns", "is_error": True}}))
    sys.exit(1)
elif mode == "fail_text":
    print("not json at all")
    sys.exit(2)
elif mode == "linger":
    import subprocess
    child = subprocess.Popen(["sleep", "25"])
    open(os.environ["CHILD_PID_FILE"], "w").write(str(child.pid))
    print(json.dumps({{"subtype": "success"}}))
elif mode == "text":
    print("not json")
elif mode == "array":
    print("[1, 2]")
elif mode == "sleep":
    import subprocess
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    open(os.environ["CHILD_PID_FILE"], "w").write(str(child.pid))
    time.sleep(60)
"""


@pytest.fixture
def fake(tmp_path: Path) -> str:
    path = tmp_path / "bin" / "fake-claude"
    path.parent.mkdir()
    path.write_text(FAKE)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    path = tmp_path / "run"
    path.mkdir()
    return path


def test_arguments_cwd_and_prompt(fake: str, run_dir: Path):
    out = run_agent("Say ok --allowedTools", run_dir, AgentSettings(command=fake))
    assert out.problem == ""
    assert out.exit_code == 0
    assert out.json is not None
    assert out.json["argv"] == [
        "-p",
        "--output-format",
        "json",
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        "Read",
        "Edit",
        "Write",
        "Glob",
        "Grep",
        "Bash",
    ]
    assert Path(out.json["cwd"]).resolve() == run_dir.resolve()
    assert out.json["stdin"] == "Say ok --allowedTools"
    assert out.started_at.utcoffset().total_seconds() == 0
    assert out.duration_ms >= 0


def test_model_is_passed_when_given(fake: str, run_dir: Path):
    out = run_agent("hi", run_dir, AgentSettings(command=fake, model="sonnet"))
    assert out.json is not None
    assert out.json["argv"][-2:] == ["--model", "sonnet"]


def test_gh_config_dir_is_empty_and_removed(fake: str, run_dir: Path):
    out = run_agent("hi", run_dir, AgentSettings(command=fake))
    assert out.json is not None
    assert out.json["gh_empty"] is True
    assert not Path(out.json["gh_config_dir"]).exists()


def test_gh_config_dir_is_removed_when_the_run_fails(
    fake: str, run_dir: Path, tmp_path: Path, monkeypatch
):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setenv("FAKE_MODE", "fail")
    out = run_agent("hi", run_dir, AgentSettings(command=fake))
    assert out.exit_code == 3
    assert list(scratch.iterdir()) == []


def test_tokens_withheld_and_other_variables_passed(
    fake: str, run_dir: Path, monkeypatch
):
    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    monkeypatch.setenv("OTHER_VAR", "kept")
    monkeypatch.setenv("GH_CONFIG_DIR", "/somewhere/else")
    out = run_agent("hi", run_dir, AgentSettings(command=fake))
    assert out.json is not None
    assert out.json["has_gh_token"] is False
    assert out.json["has_github_token"] is False
    assert out.json["other"] == "kept"
    assert out.json["gh_config_dir"] != "/somewhere/else"
    # The caller's own environment is unchanged.
    assert os.environ["GH_TOKEN"] == "secret"
    assert os.environ["GH_CONFIG_DIR"] == "/somewhere/else"


def test_timeout_stops_the_whole_process(
    fake: str, run_dir: Path, tmp_path, monkeypatch
):
    pid_file = tmp_path / "child.pid"
    monkeypatch.setenv("FAKE_MODE", "sleep")
    monkeypatch.setenv("CHILD_PID_FILE", str(pid_file))
    out = run_agent("hi", run_dir, AgentSettings(command=fake, timeout_seconds=1))
    assert out.json is None
    assert "timed out" in out.problem
    child = int(pid_file.read_text())
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the child process is still running")


def test_non_zero_exit_without_json(fake: str, run_dir: Path, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "fail")
    out = run_agent("hi", run_dir, AgentSettings(command=fake))
    assert out.json is None
    assert out.exit_code == 3
    assert out.stderr.strip() == "boom"
    assert out.problem.startswith("output is not one JSON object")
    assert "partial" in out.problem


def test_non_zero_exit_keeps_the_json(fake: str, run_dir: Path, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "fail_json")
    out = run_agent("hi", run_dir, AgentSettings(command=fake))
    assert out.json == {"subtype": "error_max_turns", "is_error": True}
    assert out.exit_code == 1
    assert out.problem == "exited with code 1"


def test_non_zero_exit_with_text_shows_the_start_of_the_output(
    fake: str, run_dir: Path, monkeypatch
):
    monkeypatch.setenv("FAKE_MODE", "fail_text")
    out = run_agent("hi", run_dir, AgentSettings(command=fake))
    assert out.json is None
    assert out.exit_code == 2
    assert out.problem == "output is not one JSON object: not json at all\n"


def test_exit_zero_with_text_shows_the_start_of_the_output(
    fake: str, run_dir: Path, monkeypatch
):
    monkeypatch.setenv("FAKE_MODE", "text")
    out = run_agent("hi", run_dir, AgentSettings(command=fake))
    assert out.json is None
    assert out.problem == "output is not one JSON object: not json\n"


def test_long_output_is_cut_to_200_characters_in_the_problem(
    run_dir: Path, tmp_path: Path
):
    path = tmp_path / "long"
    path.write_text(f"#!{sys.executable}\nprint('x' * 500)\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    out = run_agent("hi", run_dir, AgentSettings(command=str(path)))
    assert out.problem == "output is not one JSON object: " + "x" * 200


def test_lingering_child_does_not_delay_or_change_the_result(
    fake: str, run_dir: Path, tmp_path: Path, monkeypatch
):
    pid_file = tmp_path / "child.pid"
    monkeypatch.setenv("FAKE_MODE", "linger")
    monkeypatch.setenv("CHILD_PID_FILE", str(pid_file))
    began = time.monotonic()
    out = run_agent("hi", run_dir, AgentSettings(command=fake, timeout_seconds=8))
    assert time.monotonic() - began < 6
    assert out.json == {"subtype": "success"}
    assert out.exit_code == 0
    assert out.problem == ""
    child = int(pid_file.read_text())
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the child process is still running")


@pytest.mark.parametrize("mode", ["text", "array"])
def test_output_that_is_not_one_json_object(
    fake: str, run_dir: Path, monkeypatch, mode
):
    monkeypatch.setenv("FAKE_MODE", "array")
    out = run_agent("hi", run_dir, AgentSettings(command=fake))
    assert out.json is None
    assert out.exit_code == 0
    assert out.problem == "output is not one JSON object: [1, 2]\n"


def test_program_that_does_not_exist(run_dir: Path, tmp_path: Path):
    missing = str(tmp_path / "nope")
    out = run_agent("hi", run_dir, AgentSettings(command=missing))
    assert out.json is None
    assert out.exit_code is None
    assert missing in out.problem


def test_run_folder_that_does_not_exist(fake: str, tmp_path: Path):
    missing = tmp_path / "missing"
    with pytest.raises(ValueError, match=str(missing)):
        run_agent("hi", missing, AgentSettings(command=fake))


def test_run_folder_that_is_a_file(fake: str, tmp_path: Path):
    file = tmp_path / "file"
    file.write_text("x")
    with pytest.raises(ValueError, match=str(file)):
        run_agent("hi", file, AgentSettings(command=fake))
