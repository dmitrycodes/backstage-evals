import os
import stat
import subprocess
from pathlib import Path

import pytest

from backstage_evals.arm import Arm
from backstage_evals.case import Case
from backstage_evals.workdir import (
    AUTHOR_EMAIL,
    AUTHOR_NAME,
    PrepareError,
    prepare_run_dir,
    remove_run_dir,
)

ENV = {
    "GIT_AUTHOR_NAME": "Someone",
    "GIT_AUTHOR_EMAIL": "someone@example.com",
    "GIT_COMMITTER_NAME": "Someone",
    "GIT_COMMITTER_EMAIL": "someone@example.com",
}


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env={**os.environ, **ENV},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


@pytest.fixture
def source(tmp_path: Path) -> tuple[Path, str]:
    """A made-up repository. Returns it and a commit that is not a branch tip."""
    repo = tmp_path / "source"
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch", "main")
    (repo / "a.txt").write_text("one")
    (repo / "keep.txt").write_text("keep")
    (repo / "run.sh").write_text("#!/bin/sh\n")
    (repo / "run.sh").chmod(0o755)
    (repo / "sub").mkdir()
    (repo / "sub" / "b.txt").write_text("b")
    (repo / "link").symlink_to("a.txt")
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "-m", "first")
    start = git(repo, "rev-parse", "HEAD")
    git(repo, "tag", "old")
    git(repo, "branch", "other")
    (repo / "a.txt").write_text("two")
    (repo / "later.txt").write_text("later")
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "-m", "second")
    git(repo, "checkout", "--quiet", "other")
    (repo / "elsewhere.txt").write_text("x")
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "-m", "on another branch")
    git(repo, "checkout", "--quiet", "main")
    # start is now reachable from tags and branches only through later commits.
    git(repo, "tag", "-d", "old")
    return repo, start


def make_case(commit: str) -> Case:
    return Case(
        name="made-up",
        prompt="Do it.",
        repository="someone/made-up",
        starting_commit=commit,
        hidden_tests="made-up-tests",
    )


def make_arm(tmp_path: Path, overlay: bool = False) -> Arm:
    folder = tmp_path / "arms" / "made-up-arm"
    folder.mkdir(parents=True)
    if overlay:
        (folder / "overlay").mkdir()
    return Arm("made-up-arm", folder, folder / "overlay" if overlay else None)


def test_copies_files_at_the_starting_commit(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, start = source
    dest = tmp_path / "runs" / "one"
    result = prepare_run_dir(make_case(start), make_arm(tmp_path), dest, repo)
    assert result == dest
    assert (dest / "a.txt").read_text() == "one"
    assert (dest / "sub" / "b.txt").read_text() == "b"
    assert not (dest / "later.txt").exists()
    assert not (dest / "elsewhere.txt").exists()
    assert os.access(dest / "run.sh", os.X_OK)
    assert (dest / "link").is_symlink()
    assert os.readlink(dest / "link") == "a.txt"


def test_nothing_of_the_source_git_is_kept(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, start = source
    dest = prepare_run_dir(
        make_case(start), make_arm(tmp_path), tmp_path / "runs" / "one", repo
    )
    assert git(dest, "rev-list", "--all", "--count") == "1"
    assert git(dest, "remote") == ""
    assert git(dest, "tag") == ""
    assert git(dest, "branch", "--format=%(refname:short)") == "main"
    assert git(dest, "status", "--porcelain") == ""
    assert git(dest, "ls-files").split("\n") == sorted(
        ["a.txt", "keep.txt", "link", "run.sh", "sub/b.txt"]
    )
    # Nothing from the source's later commits is in the object store.
    assert (
        subprocess.run(
            ["git", "cat-file", "-e", git(repo, "rev-parse", "main")],
            cwd=dest,
            capture_output=True,
        ).returncode
        != 0
    )


def test_commit_has_fixed_author_and_names_the_commit(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, start = source
    dest = prepare_run_dir(
        make_case(start), make_arm(tmp_path), tmp_path / "runs" / "one", repo
    )
    author = git(dest, "log", "-1", "--format=%an <%ae>|%cn <%ce>")
    expected = f"{AUTHOR_NAME} <{AUTHOR_EMAIL}>"
    assert author == f"{expected}|{expected}"
    assert start in git(dest, "log", "-1", "--format=%s")


def test_overlay_replaces_keeps_and_never_deletes(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, start = source
    arm = make_arm(tmp_path, overlay=True)
    overlay = arm.overlay
    assert overlay is not None
    (overlay / "a.txt").write_text("overlaid")
    (overlay / "new").mkdir()
    (overlay / "new" / "c.txt").write_text("c")
    (overlay / "sub").mkdir()
    (overlay / "sub" / "d.txt").write_text("d")
    (overlay / "link").write_text("a file now")
    (overlay / "new" / "alias").symlink_to("c.txt")
    (overlay / "tool.sh").write_text("#!/bin/sh\n")
    (overlay / "tool.sh").chmod(0o755)
    dest = prepare_run_dir(make_case(start), arm, tmp_path / "runs" / "one", repo)
    assert (dest / "a.txt").read_text() == "overlaid"
    assert (dest / "keep.txt").read_text() == "keep"
    assert (dest / "sub" / "b.txt").read_text() == "b"
    assert (dest / "sub" / "d.txt").read_text() == "d"
    assert (dest / "new" / "c.txt").read_text() == "c"
    assert (dest / "new" / "alias").is_symlink()
    assert os.readlink(dest / "new" / "alias") == "c.txt"
    assert not (dest / "link").is_symlink()
    assert (dest / "link").read_text() == "a file now"
    assert os.access(dest / "tool.sh", os.X_OK)
    assert git(dest, "status", "--porcelain") == ""
    assert git(dest, "rev-list", "--count", "HEAD") == "1"
    assert git(dest, "show", "HEAD:a.txt") == "overlaid"
    assert git(dest, "show", "HEAD:new/c.txt") == "c"


def test_overlay_link_replaces_a_file_and_stays_a_link(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, start = source
    arm = make_arm(tmp_path, overlay=True)
    assert arm.overlay is not None
    (arm.overlay / "keep.txt").symlink_to("a.txt")
    dest = prepare_run_dir(make_case(start), arm, tmp_path / "runs" / "one", repo)
    assert (dest / "keep.txt").is_symlink()
    assert git(dest, "status", "--porcelain") == ""


def test_overlay_does_not_write_through_a_link_in_the_repository(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, start = source
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / "out").symlink_to(outside)
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "-m", "link out")
    start = git(repo, "rev-parse", "HEAD")
    arm = make_arm(tmp_path, overlay=True)
    assert arm.overlay is not None
    (arm.overlay / "out").mkdir()
    (arm.overlay / "out" / "x.txt").write_text("x")
    dest = prepare_run_dir(make_case(start), arm, tmp_path / "runs" / "one", repo)
    assert list(outside.iterdir()) == []
    assert (dest / "out" / "x.txt").read_text() == "x"


def test_arm_without_overlay_leaves_files_as_they_were(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, start = source
    dest = prepare_run_dir(
        make_case(start), make_arm(tmp_path), tmp_path / "runs" / "one", repo
    )
    assert (dest / "a.txt").read_text() == "one"


def test_empty_existing_destination_is_used(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, start = source
    dest = tmp_path / "runs" / "one"
    dest.mkdir(parents=True)
    prepare_run_dir(make_case(start), make_arm(tmp_path), dest, repo)
    assert (dest / "a.txt").exists()


def test_non_empty_destination_fails_and_changes_nothing(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, start = source
    dest = tmp_path / "runs" / "one"
    dest.mkdir(parents=True)
    (dest / "mine.txt").write_text("mine")
    with pytest.raises(PrepareError) as error:
        prepare_run_dir(make_case(start), make_arm(tmp_path), dest, repo)
    assert error.value.path == dest
    assert "not empty" in str(error.value)
    assert [p.name for p in dest.iterdir()] == ["mine.txt"]
    assert [p.name for p in dest.parent.iterdir()] == ["one"]


def test_destination_that_is_a_file_fails(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, start = source
    dest = tmp_path / "file"
    dest.write_text("x")
    with pytest.raises(PrepareError) as error:
        prepare_run_dir(make_case(start), make_arm(tmp_path), dest, repo)
    assert error.value.path == dest
    assert dest.read_text() == "x"


def test_unknown_commit_fails_and_leaves_nothing(
    tmp_path: Path, source: tuple[Path, str]
) -> None:
    repo, _ = source
    dest = tmp_path / "runs" / "one"
    with pytest.raises(PrepareError) as error:
        prepare_run_dir(make_case("0" * 40), make_arm(tmp_path), dest, repo)
    assert "git fetch failed" in str(error.value)
    assert not dest.exists()
    assert list((tmp_path / "runs").iterdir()) == []


def test_default_source_is_the_public_github_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, ...]] = []

    def fake_git(cwd: Path, *args: str) -> None:
        seen.append(args)
        if args[0] == "fetch":
            raise PrepareError(cwd, "stop here")

    monkeypatch.setattr("backstage_evals.workdir._git", fake_git)
    with pytest.raises(PrepareError):
        prepare_run_dir(make_case("a" * 40), make_arm(tmp_path), tmp_path / "d")
    url = "https://github.com/someone/made-up.git"
    assert seen[-1] == ("fetch", "--quiet", "--depth", "1", url, "a" * 40)


def test_removes_a_folder_with_read_only_files(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    target = runs / "one"
    (target / "sub").mkdir(parents=True)
    (target / "sub" / "f.txt").write_text("x")
    (target / "sub" / "f.txt").chmod(stat.S_IRUSR)
    (target / "sub").chmod(stat.S_IRUSR | stat.S_IXUSR)
    remove_run_dir(target, runs)
    assert not target.exists()
    assert runs.is_dir()


def test_removes_a_prepared_folder(tmp_path: Path, source: tuple[Path, str]) -> None:
    repo, start = source
    runs = tmp_path / "runs"
    dest = prepare_run_dir(make_case(start), make_arm(tmp_path), runs / "one", repo)
    remove_run_dir(dest, runs)
    assert not dest.exists()


def test_refuses_the_runs_folder_itself(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "keep").mkdir()
    for path in (runs, runs / ".", runs / "keep" / ".."):
        with pytest.raises(PrepareError) as error:
            remove_run_dir(path, runs)
        assert "runs folder itself" in str(error.value)
    assert (runs / "keep").is_dir()


def test_refuses_a_folder_outside_runs(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    for path in (tmp_path / "other", tmp_path, runs / ".." / "other"):
        path.mkdir(exist_ok=True)
        with pytest.raises(PrepareError) as error:
            remove_run_dir(path, runs)
        assert "outside" in str(error.value)
        assert path.is_dir()


def test_refuses_a_link_inside_runs_that_points_outside(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "f.txt").write_text("x")
    (runs / "link").symlink_to(outside)
    with pytest.raises(PrepareError) as error:
        remove_run_dir(runs / "link", runs)
    assert "symbolic link" in str(error.value)
    assert (outside / "f.txt").exists()
