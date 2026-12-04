import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from backstage_evals.arm import Arm
from backstage_evals.case import Case
from backstage_evals.patch import PatchError, apply_patch, extract_patch, head_commit
from backstage_evals.workdir import prepare_run_dir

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
    repo = tmp_path / "source"
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch", "main")
    (repo / ".gitignore").write_text("node_modules/\n*.log\n")
    (repo / "a.txt").write_text("one\ntwo\nthree\n")
    (repo / "old.txt").write_text("to delete\n")
    (repo / "rename_me.txt").write_text("".join(f"line {i}\n" for i in range(30)))
    (repo / "run.sh").write_text("#!/bin/sh\n")
    (repo / "run.sh").chmod(0o644)
    (repo / "plain.sh").write_text("#!/bin/sh\n")
    (repo / "plain.sh").chmod(0o755)
    (repo / "link").symlink_to("a.txt")
    (repo / "bin.dat").write_bytes(bytes(range(256)))
    (repo / "crlf.txt").write_bytes(b"one\r\ntwo\r\n")
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "-m", "first")
    return repo, git(repo, "rev-parse", "HEAD")


def make_case(commit: str) -> Case:
    return Case(
        name="made-up",
        prompt="Do it.",
        repository="someone/made-up",
        starting_commit=commit,
        hidden_tests="made-up-tests",
    )


def make_arm(tmp_path: Path) -> Arm:
    folder = tmp_path / "arms" / "made-up-arm"
    folder.mkdir(parents=True)
    return Arm("made-up-arm", folder, None)


@pytest.fixture
def prepare(tmp_path: Path, source: tuple[Path, str]) -> Callable[[str], Path]:
    repo, start = source
    arm = make_arm(tmp_path)

    def make(name: str) -> Path:
        return prepare_run_dir(make_case(start), arm, tmp_path / "runs" / name, repo)

    return make


def snapshot(directory: Path, ignored: tuple[str, ...] = ("node_modules",)) -> dict:
    """Names, contents, executable bits and links, leaving out .git and ignored."""
    found = {}
    for current, dirs, files in os.walk(directory):
        dirs[:] = [d for d in dirs if d != ".git" and d not in ignored]
        for name in dirs + files:
            path = Path(current) / name
            relative = str(path.relative_to(directory))
            if path.is_symlink():
                found[relative] = ("link", os.readlink(path))
            elif path.is_dir():
                found[relative] = ("dir",)
            elif not name.endswith(".log"):
                found[relative] = ("file", path.read_bytes(), os.access(path, os.X_OK))
    return found


def full_state(directory: Path) -> dict:
    """Everything in the folder, .git included, plus git's own view."""
    found = {}
    for current, dirs, files in os.walk(directory):
        for name in dirs + files:
            path = Path(current) / name
            relative = str(path.relative_to(directory))
            if path.is_symlink():
                found[relative] = os.readlink(path)
            elif path.is_file():
                found[relative] = path.read_bytes()
            else:
                found[relative] = None
    return found


def commit_all(directory: Path, message: str = "agent") -> None:
    git(directory, "add", "--all")
    git(directory, "commit", "--quiet", "-m", message)


def round_trip(
    prepare: Callable[[str], Path], change: Callable[[Path], None]
) -> tuple[Path, Path, bytes]:
    run = prepare("run")
    base = head_commit(run)
    change(run)
    patch = extract_patch(run, base)
    copy = prepare("copy")
    apply_patch(patch, copy)
    return run, copy, patch


def modify(run: Path) -> None:
    (run / "a.txt").write_text("one\nTWO\nthree\n")


def add_unstaged(run: Path) -> None:
    (run / "new.txt").write_text("new\n")
    (run / "sub").mkdir()
    (run / "sub" / "deep.txt").write_text("deep\n")


def add_staged(run: Path) -> None:
    (run / "staged.txt").write_text("staged\n")
    git(run, "add", "staged.txt")


def delete(run: Path) -> None:
    (run / "old.txt").unlink()


def rename(run: Path) -> None:
    (run / "rename_me.txt").rename(run / "renamed.txt")


def chmod(run: Path) -> None:
    (run / "run.sh").chmod(0o755)
    (run / "plain.sh").chmod(0o644)


def new_link(run: Path) -> None:
    (run / "new_link").symlink_to("old.txt")
    (run / "link").unlink()
    (run / "link").symlink_to("keep-elsewhere")


def binary(run: Path) -> None:
    (run / "bin.dat").write_bytes(bytes(reversed(range(256))))
    (run / "new.bin").write_bytes(b"\x00\x01\xff" * 100)


def odd_names(run: Path) -> None:
    (run / "with space.txt").write_text("a\n")
    (run / "naïve ファイル.txt").write_text("b\n")


def crlf(run: Path) -> None:
    (run / "crlf.txt").write_bytes(b"one\r\nTWO\r\nthree\r\n")
    (run / "new_crlf.txt").write_bytes(b"x\r\ny\r\n")


CHANGES = [
    modify,
    add_unstaged,
    add_staged,
    delete,
    rename,
    chmod,
    new_link,
    binary,
    odd_names,
    crlf,
]


@pytest.mark.parametrize("change", CHANGES, ids=lambda f: f.__name__)
def test_each_kind_of_change_round_trips(
    prepare: Callable[[str], Path], change: Callable[[Path], None]
) -> None:
    run, copy, patch = round_trip(prepare, change)
    assert patch
    assert snapshot(copy) == snapshot(run)


def test_every_kind_of_change_together(prepare: Callable[[str], Path]) -> None:
    def everything(run: Path) -> None:
        for change in CHANGES:
            if change is not new_link:
                change(run)
        (run / "new_link").symlink_to("old.txt")
        (run / "link").unlink()
        (run / "link").symlink_to("b.txt")

    run, copy, _ = round_trip(prepare, everything)
    assert snapshot(copy) == snapshot(run)
    assert (copy / "crlf.txt").read_bytes() == b"one\r\nTWO\r\nthree\r\n"
    assert os.access(copy / "run.sh", os.X_OK)
    assert not os.access(copy / "plain.sh", os.X_OK)
    assert not (copy / "old.txt").exists()
    assert os.readlink(copy / "link") == "b.txt"


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (rename, [b"rename from rename_me.txt", b"rename to renamed.txt"]),
        (chmod, [b"old mode 100644", b"new mode 100755"]),
        (new_link, [b"new file mode 120000"]),
        (binary, [b"GIT binary patch"]),
        (crlf, [b"+TWO\r\n"]),
        (delete, [b"deleted file mode 100644"]),
    ],
    ids=lambda value: getattr(value, "__name__", ""),
)
def test_the_patch_names_the_changes(
    prepare: Callable[[str], Path],
    change: Callable[[Path], None],
    expected: list[bytes],
) -> None:
    _, _, patch = round_trip(prepare, change)
    for text in expected:
        assert text in patch


def test_two_commits_on_the_base_branch(prepare: Callable[[str], Path]) -> None:
    def change(run: Path) -> None:
        modify(run)
        commit_all(run, "one")
        add_unstaged(run)
        delete(run)
        commit_all(run, "two")

    run, copy, _ = round_trip(prepare, change)
    assert snapshot(copy) == snapshot(run)
    assert git(run, "rev-parse", "--abbrev-ref", "HEAD") == "main"


def test_a_new_branch(prepare: Callable[[str], Path]) -> None:
    def change(run: Path) -> None:
        git(run, "checkout", "--quiet", "-b", "agent-work")
        modify(run)
        commit_all(run, "one")
        rename(run)
        (run / "uncommitted.txt").write_text("left over\n")

    run, copy, _ = round_trip(prepare, change)
    assert snapshot(copy) == snapshot(run)
    assert (copy / "uncommitted.txt").exists()
    assert (copy / "renamed.txt").exists()


def test_a_change_that_was_committed_then_undone_is_not_in_the_patch(
    prepare: Callable[[str], Path],
) -> None:
    def change(run: Path) -> None:
        modify(run)
        commit_all(run)
        (run / "a.txt").write_text("one\ntwo\nthree\n")

    _, _, patch = round_trip(prepare, change)
    assert patch == b""


def test_ignored_files_are_not_in_the_patch(prepare: Callable[[str], Path]) -> None:
    def change(run: Path) -> None:
        modify(run)
        (run / "node_modules" / "pkg").mkdir(parents=True)
        (run / "node_modules" / "pkg" / "index.js").write_text("x")
        (run / "debug.log").write_text("log")

    run, copy, patch = round_trip(prepare, change)
    assert b"node_modules" not in patch
    assert b"debug.log" not in patch
    assert not (copy / "node_modules").exists()
    assert not (copy / "debug.log").exists()
    assert snapshot(copy) == snapshot(run)


def test_an_empty_patch(prepare: Callable[[str], Path]) -> None:
    run = prepare("run")
    patch = extract_patch(run, head_commit(run))
    assert patch == b""
    copy = prepare("copy")
    before = full_state(copy)
    apply_patch(patch, copy)
    assert full_state(copy) == before


def test_extract_does_not_change_the_run_folder(
    prepare: Callable[[str], Path],
) -> None:
    run = prepare("run")
    base = head_commit(run)
    modify(run)
    commit_all(run)
    add_unstaged(run)
    add_staged(run)
    delete(run)
    (run / "node_modules").mkdir()
    (run / "node_modules" / "x.js").write_text("x")
    files = full_state(run)
    index = (run / ".git" / "index").read_bytes()
    branch = git(run, "rev-parse", "--abbrev-ref", "HEAD")
    head = git(run, "rev-parse", "HEAD")
    commits = git(run, "rev-list", "--all")
    status = git(run, "status", "--porcelain")
    extract_patch(run, base)
    assert full_state(run) == files
    assert (run / ".git" / "index").read_bytes() == index
    assert git(run, "rev-parse", "--abbrev-ref", "HEAD") == branch
    assert git(run, "rev-parse", "HEAD") == head
    assert git(run, "rev-list", "--all") == commits
    assert git(run, "status", "--porcelain") == status


def test_head_commit(prepare: Callable[[str], Path]) -> None:
    run = prepare("run")
    assert head_commit(run) == git(run, "rev-parse", "HEAD")
    assert len(head_commit(run)) == 40


def test_git_variables_from_the_caller_are_ignored(
    prepare: Callable[[str], Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = prepare("run")
    base = head_commit(run)
    modify(run)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nowhere"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "nowhere-index"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    assert head_commit(run) == base
    patch = extract_patch(run, base)
    copy = prepare("copy")
    apply_patch(patch, copy)
    assert snapshot(copy) == snapshot(run)


def test_functions_raise_for_a_folder_that_is_not_a_repository(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "plain"
    folder.mkdir()
    for call in (
        lambda: head_commit(folder),
        lambda: extract_patch(folder, "a" * 40),
        lambda: apply_patch(b"", folder),
        lambda: apply_patch(b"not empty", folder),
    ):
        with pytest.raises(PatchError, match="not a git repository") as caught:
            call()
        assert str(folder) in str(caught.value)


def test_a_folder_inside_another_repository_is_not_a_repository(
    prepare: Callable[[str], Path],
) -> None:
    outer = prepare("outer")
    inner = outer / "inner"
    inner.mkdir()
    with pytest.raises(PatchError, match="not a git repository"):
        extract_patch(inner, head_commit(outer))
    with pytest.raises(PatchError, match="not a git repository"):
        apply_patch(b"x", inner)


def test_a_missing_folder(tmp_path: Path) -> None:
    with pytest.raises(PatchError, match="not a folder"):
        extract_patch(tmp_path / "missing", "a" * 40)


def test_extract_raises_for_a_base_commit_that_is_not_there(
    prepare: Callable[[str], Path],
) -> None:
    run = prepare("run")
    for base in ("0" * 40, "not-a-commit", "--output=x"):
        with pytest.raises(PatchError, match="base commit") as caught:
            extract_patch(run, base)
        assert str(run) in str(caught.value)
    assert not (run / "x").exists()


def test_patch_error_is_a_value_error() -> None:
    assert issubclass(PatchError, ValueError)
    assert str(PatchError(Path("some/folder"), "bad")) == "some/folder: bad"


def test_a_patch_that_does_not_apply_changes_nothing(
    prepare: Callable[[str], Path],
) -> None:
    run = prepare("run")
    base = head_commit(run)
    (run / "new.txt").write_text("new\n")
    modify(run)
    patch = extract_patch(run, base)
    copy = prepare("copy")
    (copy / "a.txt").write_text("something else entirely\n")
    before = full_state(copy)
    with pytest.raises(PatchError, match="apply") as caught:
        apply_patch(patch, copy)
    assert str(copy) in str(caught.value)
    assert full_state(copy) == before
    assert not (copy / "new.txt").exists()


def test_bytes_that_are_not_a_patch(prepare: Callable[[str], Path]) -> None:
    copy = prepare("copy")
    before = full_state(copy)
    with pytest.raises(PatchError, match="apply"):
        apply_patch(os.urandom(200) + b"\xff\x00", copy)
    with pytest.raises(PatchError, match="apply"):
        apply_patch(b"this is not a patch\n", copy)
    assert full_state(copy) == before


def test_a_path_that_goes_up_is_refused(
    prepare: Callable[[str], Path], tmp_path: Path
) -> None:
    copy = prepare("copy")
    before = full_state(copy)
    patch = (
        b"diff --git a/../escaped.txt b/../escaped.txt\n"
        b"new file mode 100644\n"
        b"--- /dev/null\n"
        b"+++ b/../escaped.txt\n"
        b"@@ -0,0 +1 @@\n"
        b"+bad\n"
    )
    with pytest.raises(PatchError):
        apply_patch(patch, copy)
    assert not (tmp_path / "runs" / "escaped.txt").exists()
    assert not list(tmp_path.rglob("escaped.txt"))
    assert full_state(copy) == before


def test_a_file_written_through_a_new_link_is_refused(
    prepare: Callable[[str], Path], tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    copy = prepare("copy")
    before = full_state(copy)
    patch = (
        b"diff --git a/ln b/ln\n"
        b"new file mode 120000\n"
        b"--- /dev/null\n"
        b"+++ b/ln\n"
        b"@@ -0,0 +1 @@\n"
        + b"+"
        + str(outside).encode()
        + b"\n"
        + b"\\ No newline at end of file\n"
        b"diff --git a/ln/evil.txt b/ln/evil.txt\n"
        b"new file mode 100644\n"
        b"--- /dev/null\n"
        b"+++ b/ln/evil.txt\n"
        b"@@ -0,0 +1 @@\n"
        b"+bad\n"
    )
    with pytest.raises(PatchError):
        apply_patch(patch, copy)
    assert list(outside.iterdir()) == []
    assert full_state(copy) == before


def two_file_patch(prepare: Callable[[str], Path]) -> bytes:
    run = prepare("run")
    base = head_commit(run)
    (run / "a.txt").write_text("one\nTWO\nthree\n")
    (run / "new.txt").write_text("new\n")
    return extract_patch(run, base)


def test_exclude_leaves_out_the_excluded_path_and_applies_the_others(
    prepare: Callable[[str], Path],
) -> None:
    patch = two_file_patch(prepare)
    copy = prepare("copy")
    apply_patch(patch, copy, exclude=("a.txt",))
    assert (copy / "a.txt").read_text() == "one\ntwo\nthree\n"
    assert (copy / "new.txt").read_text() == "new\n"


def test_a_patch_of_only_excluded_paths_applies_as_an_empty_one(
    prepare: Callable[[str], Path],
) -> None:
    patch = two_file_patch(prepare)
    copy = prepare("copy")
    before = full_state(copy)
    apply_patch(patch, copy, exclude=("a.txt", "new.txt"))
    assert full_state(copy) == before


def test_an_empty_exclude_applies_all_of_the_patch(
    prepare: Callable[[str], Path],
) -> None:
    patch = two_file_patch(prepare)
    copy = prepare("copy")
    apply_patch(patch, copy, exclude=())
    assert (copy / "a.txt").read_text() == "one\nTWO\nthree\n"
    assert (copy / "new.txt").read_text() == "new\n"


def test_exclude_does_not_match_the_same_name_in_a_folder(
    prepare: Callable[[str], Path],
) -> None:
    run = prepare("run")
    base = head_commit(run)
    (run / "sub").mkdir()
    (run / "sub" / "a.txt").write_text("nested\n")
    patch = extract_patch(run, base)
    copy = prepare("copy")
    apply_patch(patch, copy, exclude=("a.txt",))
    assert (copy / "sub" / "a.txt").read_text() == "nested\n"


def test_a_patch_that_does_not_apply_changes_nothing_with_exclude(
    prepare: Callable[[str], Path],
) -> None:
    patch = two_file_patch(prepare)
    copy = prepare("copy")
    (copy / "a.txt").write_text("something else entirely\n")
    before = full_state(copy)
    with pytest.raises(PatchError, match="apply"):
        apply_patch(patch, copy, exclude=("new.txt",))
    assert full_state(copy) == before
    assert not (copy / "new.txt").exists()
