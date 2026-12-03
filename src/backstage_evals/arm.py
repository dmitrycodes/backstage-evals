"""The definition of one arm, and functions to load it from a folder."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from backstage_evals.case import SAFE_NAME

ARMS_DIR = Path("arms")
README_NAME = "README.md"
OVERLAY_NAME = "overlay"
FORBIDDEN_ENTRY = ".git"


@dataclass(frozen=True)
class Arm:
    """The context files laid over a repository for one run."""

    # The name of the arm's folder.
    name: str
    folder: Path
    # None means nothing is laid over: the repository as it was.
    overlay: Path | None

    def __post_init__(self) -> None:
        if not re.fullmatch(SAFE_NAME, self.name):
            raise ArmError(self.name, self.folder, "the arm name is not safe")
        if self.folder.name != self.name:
            raise ArmError(
                self.name, self.folder, "the arm name is not the name of its folder"
            )


class ArmError(ValueError):
    """An arm could not be loaded. Says which arm and which path."""

    def __init__(self, name: str, path: Path, message: str):
        super().__init__(f"arm {name!r} at {path}: {message}")
        self.name = name
        self.path = path


def _check_overlay(name: str, overlay: Path) -> None:
    """Reject .git entries and symbolic links that leave the overlay."""
    root = Path(os.path.realpath(overlay))
    for current, dirs, files in os.walk(overlay):  # does not follow links
        for entry in dirs + files:
            path = Path(current) / entry
            if entry == FORBIDDEN_ENTRY:
                raise ArmError(name, path, f"the overlay contains a {FORBIDDEN_ENTRY}")
            if path.is_symlink():
                if os.path.isabs(os.readlink(path)):
                    raise ArmError(name, path, "a symbolic link has an absolute target")
                if not Path(os.path.realpath(path)).is_relative_to(root):
                    raise ArmError(
                        name, path, "a symbolic link points outside the overlay"
                    )


def load_arm(name: str, directory: Path = ARMS_DIR) -> Arm:
    """Load one arm by name. Raises ArmError on any failure."""
    folder = directory / name
    if not re.fullmatch(SAFE_NAME, name):
        raise ArmError(name, folder, "the arm name is not safe")
    if not folder.is_dir():
        raise ArmError(name, folder, "the arm folder does not exist")
    if not (folder / README_NAME).is_file():
        raise ArmError(name, folder / README_NAME, f"the arm has no {README_NAME}")
    overlay = folder / OVERLAY_NAME
    if not os.path.lexists(overlay):
        return Arm(name, folder, None)
    if overlay.is_symlink() or not overlay.is_dir():
        raise ArmError(name, overlay, "the overlay is not a folder")
    _check_overlay(name, overlay)
    return Arm(name, folder, overlay)


def load_arms(directory: Path = ARMS_DIR) -> list[Arm]:
    """Load every arm in a folder, sorted by name. Files in the folder are ignored."""
    folders = sorted(p for p in directory.iterdir() if p.is_dir())
    return [load_arm(p.name, directory) for p in folders]
