"""Build the copy of a repository that a run is graded in."""

import os
from dataclasses import dataclass
from pathlib import Path

from backstage_evals.arm import Arm
from backstage_evals.case import Case
from backstage_evals.patch import apply_patch
from backstage_evals.workdir import lay_over, prepare_run_dir, remove_run_dir

# Paths, relative to the repository root, that are never taken from the agent's
# patch: they decide how the tests run, so the copy keeps the starting version.
PROTECTED_PATHS: tuple[str, ...] = ("playwright.config.ts",)

TEST_FILE_SUFFIX = ".test.ts"
CASES_FOLDER = "cases"
FORBIDDEN_ENTRY = ".git"


class GradeError(ValueError):
    """The hidden tests are not set up as expected. Says which path."""

    def __init__(self, path: Path, message: str):
        super().__init__(f"{path}: {message}")
        self.path = path


@dataclass(frozen=True)
class GradedCopy:
    # The copy.
    path: Path
    # Every hidden test file, relative to the copy, written with "/", sorted.
    test_files: tuple[str, ...]


def _find_test_files(folder: Path) -> tuple[str, ...]:
    """Check the hidden-tests folder and list its test files."""
    if folder.is_symlink():
        raise GradeError(folder, "the hidden-tests folder is a symbolic link")
    if not os.path.lexists(folder):
        raise GradeError(folder, "the hidden-tests folder does not exist")
    if not folder.is_dir():
        raise GradeError(folder, "the hidden-tests path is not a folder")
    found: list[str] = []
    for current, dirs, files in os.walk(folder):  # does not follow links
        for name in dirs + files:
            path = Path(current) / name
            if name == FORBIDDEN_ENTRY:
                raise GradeError(path, f"the hidden tests contain a {FORBIDDEN_ENTRY}")
            if path.is_symlink():
                raise GradeError(path, "the hidden tests contain a symbolic link")
        for name in files:
            if name.endswith(TEST_FILE_SUFFIX):
                relative = (Path(current) / name).relative_to(folder)
                found.append(relative.as_posix())
    if not found:
        raise GradeError(folder, f"the hidden tests hold no {TEST_FILE_SUFFIX} file")
    return tuple(sorted(found))


def prepare_graded_copy(
    case: Case,
    arm: Arm,
    patch: bytes,
    tests_root: Path,
    destination: Path,
    source: str | Path | None = None,
) -> GradedCopy:
    """Build the copy at destination and return it.

    The copy is the repository at the case's starting commit with the arm's
    overlay, then the patch except for PROTECTED_PATHS, then the case's hidden
    tests laid over it. Installs and runs nothing.

    Raises GradeError if the hidden tests are not set up as expected, and
    PatchError if the patch does not apply. Whenever it raises, nothing is left
    at destination.
    """
    tests_folder = tests_root / CASES_FOLDER / case.hidden_tests
    test_files = _find_test_files(tests_folder)
    prepare_run_dir(case, arm, destination, source)
    try:
        apply_patch(patch, destination, exclude=PROTECTED_PATHS)
        lay_over(tests_folder, destination)
    except BaseException:
        remove_run_dir(destination, runs_dir=destination.parent)
        raise
    return GradedCopy(path=destination, test_files=test_files)
