"""Take an agent's changes out of a run folder as a patch, and apply a patch."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from backstage_evals.workdir import git_env


class PatchError(ValueError):
    """A patch could not be made or applied. Says which folder."""

    def __init__(self, directory: Path, message: str):
        super().__init__(f"{directory}: {message}")
        self.directory = directory


def _run(
    directory: Path,
    *args: str,
    env: dict[str, str] | None = None,
    stdin: bytes | None = None,
) -> bytes:
    """Run git in directory and return its output. Raise PatchError on failure."""
    try:
        result = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args],
            cwd=directory,
            env=env if env is not None else git_env(),
            input=stdin,
            capture_output=True,
        )
    except OSError as error:
        raise PatchError(directory, f"git could not run: {error}") from error
    if result.returncode != 0:
        message = result.stderr.decode(errors="replace").strip()
        raise PatchError(directory, f"git {args[0]} failed: {message}")
    return result.stdout


def _check_repository(directory: Path) -> None:
    """Fail unless directory is itself the top folder of a git repository.

    A folder inside some other repository is not one: git would find the
    outer one and the patch would be about the wrong files.
    """
    if not directory.is_dir():
        raise PatchError(directory, "not a folder")
    try:
        top = _run(directory, "rev-parse", "--show-toplevel").decode().strip()
    except PatchError as error:
        raise PatchError(directory, "not a git repository") from error
    if os.path.realpath(top) != os.path.realpath(directory):
        raise PatchError(directory, "not a git repository")


def head_commit(directory: Path) -> str:
    """The id of the commit that HEAD points to in directory."""
    _check_repository(directory)
    return (
        _run(directory, "rev-parse", "--verify", "--end-of-options", "HEAD^{commit}")
        .decode()
        .strip()
    )


def extract_patch(run_dir: Path, base_commit: str) -> bytes:
    """The patch from base_commit to what run_dir holds now.

    Covers committed, staged, unstaged and new files, and leaves out files the
    ignore rules exclude, unless base_commit already holds them. Changes
    nothing in run_dir: the work is done in a temporary index and object
    folder that are removed afterwards.
    """
    _check_repository(run_dir)
    try:
        base = (
            _run(
                run_dir,
                "rev-parse",
                "--verify",
                "--end-of-options",
                f"{base_commit}^{{commit}}",
            )
            .decode()
            .strip()
        )
    except PatchError as error:
        raise PatchError(
            run_dir, f"the base commit {base_commit!r} is not in it"
        ) from error
    git_dir = Path(_run(run_dir, "rev-parse", "--absolute-git-dir").decode().strip())
    scratch = Path(tempfile.mkdtemp(prefix=".extract-", dir=git_dir))
    try:
        (scratch / "objects").mkdir()
        env = git_env()
        env["GIT_INDEX_FILE"] = str(scratch / "index")
        env["GIT_OBJECT_DIRECTORY"] = str(scratch / "objects")
        env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = str(git_dir / "objects")
        # Start from the base so a file the base holds is compared even if
        # the ignore rules would exclude it.
        _run(run_dir, "read-tree", base, env=env)
        _run(run_dir, "add", "--all", env=env)
        return _run(
            run_dir,
            "diff",
            "--cached",
            "--binary",
            "--full-index",
            "--find-renames",
            "--no-ext-diff",
            "--no-textconv",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            base,
            env=env,
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def apply_patch(patch: bytes, directory: Path, exclude: tuple[str, ...] = ()) -> None:
    """Apply patch to the files in directory, a git repository.

    Changes nothing if the patch does not apply. An empty patch changes
    nothing. git refuses paths outside the folder, and paths that go through
    a symbolic link. A change to a path in exclude is left out, and a patch
    that changes only excluded paths applies as an empty one.
    """
    _check_repository(directory)
    if not patch:
        return
    excludes = [f"--exclude={path}" for path in exclude]
    _run(
        directory,
        "apply",
        "--binary",
        "--whitespace=nowarn",
        *excludes,
        "-",
        stdin=patch,
    )
