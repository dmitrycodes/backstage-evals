"""Prepare the folder an agent works in, and remove it afterwards."""

import os
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from backstage_evals.arm import Arm
from backstage_evals.case import Case

RUNS_DIR = Path("runs")
GITHUB_URL = "https://github.com/{repository}.git"

# Fixed and made up, so the commit never depends on the person's git setup.
AUTHOR_NAME = "backstage-evals"
AUTHOR_EMAIL = "backstage-evals@example.invalid"
COMMIT_DATE = "2000-01-01T00:00:00+0000"
BRANCH = "main"


class PrepareError(ValueError):
    """A folder could not be prepared or removed. Says which path."""

    def __init__(self, path: Path, message: str):
        super().__init__(f"{path}: {message}")
        self.path = path


def _git_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_AUTHOR_NAME=AUTHOR_NAME,
        GIT_AUTHOR_EMAIL=AUTHOR_EMAIL,
        GIT_AUTHOR_DATE=COMMIT_DATE,
        GIT_COMMITTER_NAME=AUTHOR_NAME,
        GIT_COMMITTER_EMAIL=AUTHOR_EMAIL,
        GIT_COMMITTER_DATE=COMMIT_DATE,
    )
    return env


def _git(cwd: Path, *args: str) -> None:
    result = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args],
        cwd=cwd,
        env=_git_env(),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise PrepareError(cwd, f"git {args[0]} failed: {result.stderr.strip()}")


def _remove_entry(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _lay_over(overlay: Path, target: Path) -> None:
    """Copy the overlay onto target: replace same paths, keep the rest."""
    for current, dirs, files in os.walk(overlay):  # does not follow links
        relative = Path(current).relative_to(overlay)
        for name in dirs + files:
            source = Path(current) / name
            destination = target / relative / name
            if source.is_dir() and not source.is_symlink():
                # A link or file in the way is replaced, so nothing is written
                # through a link that points out of the folder.
                if destination.is_symlink() or destination.is_file():
                    destination.unlink()
                destination.mkdir(exist_ok=True)
                shutil.copymode(source, destination)
            else:
                if os.path.lexists(destination):
                    _remove_entry(destination)
                shutil.copy2(source, destination, follow_symlinks=False)


def _is_empty_dir(path: Path) -> bool:
    return path.is_dir() and not any(path.iterdir())


def prepare_run_dir(
    case: Case, arm: Arm, destination: Path, source: str | Path | None = None
) -> Path:
    """Prepare destination and return it.

    The folder holds the repository's files at the case's starting commit, with
    the arm's overlay laid over them, as a git repository with one commit and
    no remote. Fails and changes nothing if destination exists and is not empty.
    """
    if os.path.lexists(destination) and not _is_empty_dir(destination):
        raise PrepareError(destination, "the destination exists and is not empty")
    if source is None:
        source = GITHUB_URL.format(repository=case.repository)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".prepare-", dir=destination.parent))
    try:
        work = staging / "work"
        work.mkdir()
        _git(work, "init", "--quiet")
        _git(
            work, "fetch", "--quiet", "--depth", "1", str(source), case.starting_commit
        )
        _git(work, "checkout", "--quiet", "--detach", "FETCH_HEAD")
        shutil.rmtree(work / ".git")
        if arm.overlay is not None:
            _lay_over(arm.overlay, work)
        _git(work, "init", "--quiet", "--initial-branch", BRANCH)
        _git(work, "add", "--all", "--force")
        _git(
            work,
            "commit",
            "--quiet",
            "--allow-empty",
            "--no-verify",
            "-m",
            f"Starting commit {case.starting_commit}",
        )
        if os.path.lexists(destination):
            destination.rmdir()
        work.rename(destination)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return destination


def _make_writable(function: Callable[..., object], path: str, error: object) -> None:
    """Make a read-only entry and its folder writable, then try again."""
    parent = os.path.dirname(path)
    os.chmod(parent, os.stat(parent).st_mode | stat.S_IRWXU)
    if not os.path.islink(path):
        os.chmod(path, os.stat(path).st_mode | stat.S_IRWXU)
    function(path)


def remove_run_dir(path: Path, runs_dir: Path = RUNS_DIR) -> None:
    """Remove a prepared folder, read-only files included.

    Refuses a folder that is not inside runs_dir, runs_dir itself and a link.
    """
    absolute = Path(os.path.abspath(path))
    root = Path(os.path.realpath(runs_dir))
    if path.is_symlink():
        raise PrepareError(path, "refusing to remove a symbolic link")
    if Path(os.path.realpath(absolute)) == root:
        raise PrepareError(path, "refusing to remove the runs folder itself")
    if not Path(os.path.realpath(absolute)).is_relative_to(root):
        raise PrepareError(path, f"refusing to remove a folder outside {runs_dir}")
    if not path.is_dir():
        raise PrepareError(path, "not a folder")
    shutil.rmtree(path, onexc=_make_writable)
