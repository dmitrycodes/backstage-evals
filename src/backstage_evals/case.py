"""The definition of one evaluation case, and functions to load it from a file."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

CASES_DIR = Path("cases")
CASE_FILE_SUFFIX = ".yaml"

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
        pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$",
    )
    # A full commit id, in lowercase.
    starting_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    # The name of the hidden tests that check the result.
    hidden_tests: str = Field(pattern=SAFE_NAME)


def load_case(path: Path) -> Case:
    """Load one case from a YAML file. Raises on any invalid field."""
    data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: a case file must be a mapping of fields")
    return Case.model_validate(data)


def load_cases(directory: Path = CASES_DIR) -> list[Case]:
    """Load every case file in a folder, sorted by file name.

    Raises if two files have the same case name.
    """
    cases: list[Case] = []
    seen: dict[str, Path] = {}
    for path in sorted(directory.glob(f"*{CASE_FILE_SUFFIX}")):
        case = load_case(path)
        if case.name in seen:
            raise ValueError(
                f"duplicate case name {case.name!r} in {seen[case.name]} and {path}"
            )
        seen[case.name] = path
        cases.append(case)
    return cases
