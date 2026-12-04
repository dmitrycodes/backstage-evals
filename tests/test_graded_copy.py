import os
import subprocess
from pathlib import Path

import pytest

from backstage_evals.arm import Arm
from backstage_evals.case import Case
from backstage_evals.graded_copy import (
    PROTECTED_PATHS,
    GradedCopy,
    GradeError,
    prepare_graded_copy,
)
from backstage_evals.patch import PatchError

ENV = {
    "GIT_AUTHOR_NAME": "Someone",
    "GIT_AUTHOR_EMAIL": "someone@example.com",
    "GIT_COMMITTER_NAME": "Someone",
    "GIT_COMMITTER_EMAIL": "someone@example.com",
}

CONFIG = "playwright.config.ts"
HIDDEN = "made-up-tests"


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env={**os.environ, **ENV},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def source(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "source"
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch", "main")
    write(repo / CONFIG, "timeout: 30\n")
    write(repo / "sub" / CONFIG, "nested: 1\n")
    write(repo / "app.txt", "one\ntwo\n")
    write(repo / "package.json", '{"a": 1}\n')
    write(repo / "e2e" / "agent.test.ts", "agent v1\n")
    write(repo / "e2e" / "other.test.ts", "other v1\n")
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "-m", "first")
    return repo, git(repo, "rev-parse", "HEAD").strip()


def make_case(commit: str) -> Case:
    return Case(
        name="made-up",
        prompt="Do it.",
        repository="someone/made-up",
        starting_commit=commit,
        hidden_tests=HIDDEN,
    )


@pytest.fixture
def arm(tmp_path: Path) -> Arm:
    folder = tmp_path / "arms" / "made-up-arm"
    folder.mkdir(parents=True)
    return Arm("made-up-arm", folder, None)


@pytest.fixture
def tests_root(tmp_path: Path) -> Path:
    root = tmp_path / "hidden"
    folder = root / "cases" / HIDDEN
    write(folder / "e2e" / "agent.test.ts", "hidden agent\n")
    write(folder / "e2e" / "b.test.ts", "hidden b\n")
    write(folder / "a.test.ts", "hidden a\n")
    write(folder / "e2e" / "helper.ts", "helper\n")
    return root


def make_patch(source_repo: Path, tmp_path: Path, edit: dict[str, str | None]) -> bytes:
    """A patch from the source repository's files to the edited files."""
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "--quiet", str(source_repo), str(clone))
    for name, text in edit.items():
        if text is None:
            (clone / name).unlink()
        else:
            write(clone / name, text)
    git(clone, "add", "--all")
    return git(clone, "diff", "--cached", "--binary", "--full-index").encode()


def read(path: Path) -> str:
    return path.read_text()


def files_of(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): read(p)
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def test_protected_paths_hold_the_playwright_config() -> None:
    assert PROTECTED_PATHS == (CONFIG,)


def test_applies_the_patch_except_protected_paths(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    repo, start = source
    patch = make_patch(
        repo,
        tmp_path,
        {CONFIG: "timeout: 999\n", "app.txt": "one\ntwo\nthree\n"},
    )
    copy = prepare_graded_copy(
        make_case(start), arm, patch, tests_root, tmp_path / "out" / "copy", repo
    )
    assert isinstance(copy, GradedCopy)
    assert copy.path == tmp_path / "out" / "copy"
    assert read(copy.path / "app.txt") == "one\ntwo\nthree\n"
    assert read(copy.path / CONFIG) == "timeout: 30\n"


def test_only_the_root_config_is_protected(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    repo, start = source
    patch = make_patch(repo, tmp_path, {"sub/" + CONFIG: "nested: 2\n"})
    copy = prepare_graded_copy(
        make_case(start), arm, patch, tests_root, tmp_path / "copy", repo
    )
    assert read(copy.path / "sub" / CONFIG) == "nested: 2\n"


def test_other_config_files_are_applied(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    repo, start = source
    patch = make_patch(repo, tmp_path, {"package.json": '{"a": 2}\n'})
    copy = prepare_graded_copy(
        make_case(start), arm, patch, tests_root, tmp_path / "copy", repo
    )
    assert read(copy.path / "package.json") == '{"a": 2}\n'


def test_patch_of_only_a_protected_file_gives_start_plus_hidden_tests(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    repo, start = source
    patch = make_patch(repo, tmp_path, {CONFIG: "timeout: 999\n"})
    copy = prepare_graded_copy(
        make_case(start), arm, patch, tests_root, tmp_path / "copy", repo
    )
    reference = prepare_graded_copy(
        make_case(start), arm, b"", tests_root, tmp_path / "reference", repo
    )
    assert files_of(copy.path) == files_of(reference.path)
    assert read(copy.path / CONFIG) == "timeout: 30\n"
    assert read(copy.path / "e2e" / "agent.test.ts") == "hidden agent\n"


def test_hidden_file_replaces_the_agents_and_others_stay(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    repo, start = source
    patch = make_patch(
        repo,
        tmp_path,
        {
            "e2e/agent.test.ts": "agent v2\n",
            "e2e/other.test.ts": "other v2\n",
            "e2e/new.test.ts": "new\n",
        },
    )
    copy = prepare_graded_copy(
        make_case(start), arm, patch, tests_root, tmp_path / "copy", repo
    )
    assert read(copy.path / "e2e" / "agent.test.ts") == "hidden agent\n"
    assert read(copy.path / "e2e" / "other.test.ts") == "other v2\n"
    assert read(copy.path / "e2e" / "new.test.ts") == "new\n"
    assert "e2e/other.test.ts" not in copy.test_files
    assert "e2e/new.test.ts" not in copy.test_files


def test_test_files_are_sorted_relative_and_only_test_files(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    repo, start = source
    copy = prepare_graded_copy(
        make_case(start), arm, b"", tests_root, tmp_path / "copy", repo
    )
    assert copy.test_files == (
        "a.test.ts",
        "e2e/agent.test.ts",
        "e2e/b.test.ts",
    )
    # A helper is laid over the copy but not listed.
    assert read(copy.path / "e2e" / "helper.ts") == "helper\n"


def test_the_arm_overlay_is_in_the_copy(
    tmp_path: Path, source: tuple[Path, str], tests_root: Path
) -> None:
    repo, start = source
    folder = tmp_path / "arms" / "with-overlay"
    write(folder / "overlay" / "AGENTS.md", "context\n")
    arm = Arm("with-overlay", folder, folder / "overlay")
    copy = prepare_graded_copy(
        make_case(start), arm, b"", tests_root, tmp_path / "copy", repo
    )
    assert read(copy.path / "AGENTS.md") == "context\n"


def folder_of(tests_root: Path) -> Path:
    return tests_root / "cases" / HIDDEN


def run_and_expect_grade_error(
    tmp_path: Path,
    source: tuple[Path, str],
    arm: Arm,
    tests_root: Path,
    named: Path,
) -> Path:
    repo, start = source
    destination = tmp_path / "out" / "copy"
    with pytest.raises(GradeError) as raised:
        prepare_graded_copy(make_case(start), arm, b"", tests_root, destination, repo)
    assert str(named) in str(raised.value)
    assert raised.value.path == named
    assert not os.path.lexists(destination)
    return destination


def test_missing_hidden_tests_folder(
    tmp_path: Path, source: tuple[Path, str], arm: Arm
) -> None:
    root = tmp_path / "empty-root"
    root.mkdir()
    run_and_expect_grade_error(tmp_path, source, arm, root, folder_of(root))


def test_hidden_tests_path_that_is_a_file(
    tmp_path: Path, source: tuple[Path, str], arm: Arm
) -> None:
    root = tmp_path / "root"
    write(folder_of(root), "not a folder\n")
    run_and_expect_grade_error(tmp_path, source, arm, root, folder_of(root))


def test_hidden_tests_folder_that_is_a_link(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    real = tmp_path / "elsewhere"
    real.mkdir()
    write(real / "x.test.ts", "x\n")
    root = tmp_path / "root"
    (root / "cases").mkdir(parents=True)
    folder_of(root).symlink_to(real)
    run_and_expect_grade_error(tmp_path, source, arm, root, folder_of(root))


def test_folder_without_a_test_file(
    tmp_path: Path, source: tuple[Path, str], arm: Arm
) -> None:
    root = tmp_path / "root"
    write(folder_of(root) / "helper.ts", "helper\n")
    write(folder_of(root) / "notes.test.ts.bak", "x\n")
    run_and_expect_grade_error(tmp_path, source, arm, root, folder_of(root))


def test_symbolic_link_at_any_depth(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    link = folder_of(tests_root) / "e2e" / "link.ts"
    link.symlink_to("helper.ts")
    run_and_expect_grade_error(tmp_path, source, arm, tests_root, link)


def test_dangling_symbolic_link(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    link = folder_of(tests_root) / "dangling"
    link.symlink_to("nowhere")
    run_and_expect_grade_error(tmp_path, source, arm, tests_root, link)


def test_git_folder_at_any_depth(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    entry = folder_of(tests_root) / "e2e" / ".git"
    write(entry / "config", "x\n")
    run_and_expect_grade_error(tmp_path, source, arm, tests_root, entry)


def test_git_file_at_any_depth(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    entry = folder_of(tests_root) / ".git"
    write(entry, "gitdir: elsewhere\n")
    run_and_expect_grade_error(tmp_path, source, arm, tests_root, entry)


def test_patch_that_does_not_apply_raises_and_leaves_nothing(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    repo, start = source
    patch = make_patch(repo, tmp_path, {"app.txt": "one\nchanged\n"})
    write(repo / "app.txt", "completely\ndifferent\n")
    git(repo, "commit", "--quiet", "--all", "-m", "second")
    bad = patch.replace(b"two", b"zzz")
    destination = tmp_path / "out" / "copy"
    with pytest.raises(PatchError):
        prepare_graded_copy(make_case(start), arm, bad, tests_root, destination, repo)
    assert not os.path.lexists(destination)


def test_empty_existing_destination_is_removed_on_failure(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    repo, start = source
    destination = tmp_path / "copy"
    destination.mkdir()
    with pytest.raises(PatchError):
        prepare_graded_copy(
            make_case(start), arm, b"not a patch\n", tests_root, destination, repo
        )
    assert not os.path.lexists(destination)


def test_non_empty_destination_is_left_alone(
    tmp_path: Path, source: tuple[Path, str], arm: Arm, tests_root: Path
) -> None:
    repo, start = source
    destination = tmp_path / "copy"
    write(destination / "mine.txt", "keep\n")
    with pytest.raises(ValueError):
        prepare_graded_copy(make_case(start), arm, b"", tests_root, destination, repo)
    assert read(destination / "mine.txt") == "keep\n"
