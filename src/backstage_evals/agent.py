"""Run Claude Code headless in a prepared folder and capture what it printed."""

import json
import os
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Never passed on, so the agent under test cannot read private repositories.
WITHHELD_ENV = ("GH_TOKEN", "GITHUB_TOKEN")
ALLOWED_TOOLS = ("Read", "Edit", "Write", "Glob", "Grep", "Bash")


@dataclass(frozen=True)
class AgentSettings:
    command: str = "claude"
    timeout_seconds: float = 1800
    model: str | None = None


@dataclass(frozen=True)
class AgentOutput:
    """What one headless run printed. Nothing here is written to a file."""

    json: dict[str, Any] | None
    exit_code: int | None
    stderr: str
    started_at: datetime
    duration_ms: int
    problem: str  # empty only when the exit code is 0 and json is set


def build_args(settings: AgentSettings) -> list[str]:
    args = [
        settings.command,
        "-p",
        "--output-format",
        "json",
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        *ALLOWED_TOOLS,
    ]
    if settings.model:
        args += ["--model", settings.model]
    return args


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def run_agent(
    prompt: str, run_dir: Path, settings: AgentSettings | None = None
) -> AgentOutput:
    """Run Claude Code in `run_dir` with `prompt` on standard input.

    Waits for the process itself to exit, within the timeout, then kills its
    whole process group and reads what is left on the pipes. `json` holds
    standard output when it is one JSON object, whatever the exit code, except
    after a timeout. `problem` is empty only when the exit code is 0 and `json`
    is set.

    Raises ValueError, naming the path, if `run_dir` is not a folder. Every
    other failure is reported in `problem` instead of raised.
    """
    settings = settings or AgentSettings()
    run_dir = Path(run_dir)
    if not run_dir.is_dir():
        raise ValueError(f"{run_dir}: run folder does not exist or is not a folder")

    started_at = datetime.now(UTC)
    start = time.monotonic()
    exit_code: int | None = None
    stdout = stderr = ""
    problem = ""

    with tempfile.TemporaryDirectory(prefix="gh-config-") as gh_config:
        env = {k: v for k, v in os.environ.items() if k not in WITHHELD_ENV}
        env["GH_CONFIG_DIR"] = gh_config
        try:
            proc = subprocess.Popen(
                build_args(settings),
                cwd=run_dir,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        except OSError as exc:
            problem = f"could not start {settings.command!r}: {exc}"
        else:
            chunks: dict[str, str] = {"out": "", "err": ""}

            def read(name: str, pipe) -> None:
                chunks[name] = pipe.read()

            def feed() -> None:
                try:
                    proc.stdin.write(prompt)
                    proc.stdin.close()
                except OSError:
                    pass

            threads = [
                threading.Thread(target=read, args=("out", proc.stdout), daemon=True),
                threading.Thread(target=read, args=("err", proc.stderr), daemon=True),
                threading.Thread(target=feed, daemon=True),
            ]
            for thread in threads:
                thread.start()
            try:
                exit_code = proc.wait(timeout=settings.timeout_seconds)
            except subprocess.TimeoutExpired:
                problem = f"timed out after {settings.timeout_seconds} seconds"
            finally:
                # Also stops anything the process left running.
                _kill_group(proc)
                proc.wait()
                for thread in threads:
                    thread.join(timeout=5)
            stdout, stderr = chunks["out"], chunks["err"]

    duration_ms = int((time.monotonic() - start) * 1000)
    parsed: dict[str, Any] | None = None
    if exit_code is not None:
        try:
            value = json.loads(stdout)
        except json.JSONDecodeError:
            value = None
        if isinstance(value, dict):
            parsed = value
            if exit_code != 0:
                problem = f"exited with code {exit_code}"
        else:
            problem = f"output is not one JSON object: {stdout[:200]}"
    return AgentOutput(parsed, exit_code, stderr, started_at, duration_ms, problem)
