"""The definition of one evaluation case, and functions to load it from a file."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

CASES_DIR = Path("cases")
CASE_FILE_SUFFIX = ".yaml"
# Not accepted, and not ignored either: a case in such a file would go unnoticed.
REJECTED_SUFFIX = ".yml"

# Used in file and folder names, so only safe characters. Must start with a
# letter or digit, so a name can never be "." or "..".
SAFE_NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"


class Case(BaseModel):
    """One task for an agent. The hidden tests are named here, never stored."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=SAFE_NAME)
    # The text the agent receives, such as the text of an issue.
    prompt: str = Field(min_length=1)
    # As owner/name.
    repository: str = Field(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9._-]*$",
    )
    # A full commit id, in lowercase.
    starting_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    # The name of the hidden tests that check the result.
    hidden_tests: str = Field(pattern=SAFE_NAME)


class CaseFileError(ValueError):
    """A case file could not be loaded. Says which file, and which fields if any."""

    def __init__(self, path: Path, message: str, fields: tuple[str, ...] = ()):
        super().__init__(f"{path}: {message}")
        self.path = path
        # The names of the fields the error points at.
        self.fields = fields


def load_case(path: Path) -> Case:
    """Load one case from a YAML file. Raises CaseFileError on any failure."""
    try:
        data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise CaseFileError(path, f"cannot read the file: {error}") from error
    if not isinstance(data, dict):
        raise CaseFileError(path, "a case file must be a mapping of fields")
    try:
        return Case.model_validate(data)
    except ValidationError as error:
        problems = error.errors(include_url=False)
        fields = tuple(str(p["loc"][0]) for p in problems if p["loc"])
        message = "; ".join(
            f"{'.'.join(str(x) for x in p['loc'])}: {p['msg']}" for p in problems
        )
        raise CaseFileError(path, message, fields) from error


def load_cases(directory: Path = CASES_DIR) -> list[Case]:
    """Load every case file in a folder, sorted by file name.

    Raises if a file ends in .yml or if two files have the same case name.
    """
    wrong_suffix = sorted(directory.glob(f"*{REJECTED_SUFFIX}"))
    if wrong_suffix:
        raise CaseFileError(
            wrong_suffix[0], f"case files must end in {CASE_FILE_SUFFIX}, not .yml"
        )
    cases: list[Case] = []
    seen: dict[str, Path] = {}
    for path in sorted(directory.glob(f"*{CASE_FILE_SUFFIX}")):
        case = load_case(path)
        if case.name in seen:
            raise CaseFileError(
                path, f"duplicate case name {case.name!r}, also in {seen[case.name]}"
            )
        seen[case.name] = path
        cases.append(case)
    return cases
