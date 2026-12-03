"""The result record for one run, and functions to write and read it."""

from datetime import UTC
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

SCHEMA_VERSION = 1
KNOWN_SCHEMA_VERSIONS = {SCHEMA_VERSION}

AgentRole = Literal["coder", "reviewer", "chat", "spec"]

# Raw results are ignored by git (see .gitignore). Never commit them.
RAW_RESULTS_DIR = Path("results/raw")


class Tokens(BaseModel):
    """Token counts as Claude Code reports them."""

    model_config = ConfigDict(extra="forbid")

    input: int = Field(ge=0)
    cache_creation: int = Field(ge=0)
    cache_read: int = Field(ge=0)
    output: int = Field(ge=0)

    @computed_field
    @property
    def total_input(self) -> int:
        """Total input: the sum of the three input counts. Never stored."""
        return self.input + self.cache_creation + self.cache_read


class RunResult(BaseModel):
    """One run, in a form that does not depend on which agent was run."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int
    # Used as the file name, so only safe characters.
    run_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    agent_role: AgentRole
    runner: str = Field(min_length=1)
    model: str = Field(min_length=1)
    case: str = Field(min_length=1)
    arm: str = Field(min_length=1)
    # Counts from 1.
    repeat: int = Field(ge=1)
    started_at: AwareDatetime
    duration_ms: int = Field(ge=0)
    turns: int = Field(ge=0)
    # The id of an earlier run whose output this run took as its input.
    source_run_id: str | None = None

    tokens: Tokens

    subtype: str
    stop_reason: str | None
    terminal_reason: str | None
    permission_denials: int = Field(ge=0)
    # List-price cost in dollars. Stored, but nothing scores it.
    cost_usd: float = Field(ge=0)

    valid: bool
    invalid_reason: str | None = None
    # None until the run is graded.
    passed: bool | None = None

    # Anything specific to one kind of agent, such as the diff for a coder.
    details: Any = None

    @field_validator("schema_version")
    @classmethod
    def _known_schema_version(cls, value: int) -> int:
        if value not in KNOWN_SCHEMA_VERSIONS:
            raise ValueError(
                f"unknown schema version {value}, "
                f"this code reads {sorted(KNOWN_SCHEMA_VERSIONS)}"
            )
        return value

    @field_validator("started_at")
    @classmethod
    def _to_utc(cls, value: AwareDatetime) -> AwareDatetime:
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def _check_invalid_reason(self) -> "RunResult":
        if self.valid and self.invalid_reason is not None:
            raise ValueError("invalid_reason must be empty when the run is valid")
        if not self.valid and not self.invalid_reason:
            raise ValueError("invalid_reason is required when the run is invalid")
        return self


def write_result(result: RunResult, directory: Path = RAW_RESULTS_DIR) -> Path:
    """Write a record as JSON under the raw results folder and return its path.

    Raises FileExistsError if a file for this run id exists; it is left untouched.
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{result.run_id}.json"
    # total_input is computed on read, so it is not stored.
    text = result.model_dump_json(indent=2, exclude={"tokens": {"total_input"}})
    try:
        # Mode "x" fails instead of replacing an existing file.
        with path.open("x", encoding="utf-8") as file:
            file.write(text + "\n")
    except FileExistsError:
        raise FileExistsError(
            f"result file already exists, not overwriting: {path}"
        ) from None
    return path


def read_result(path: Path) -> RunResult:
    """Read a record back. Raises pydantic.ValidationError naming any bad field."""
    return RunResult.model_validate_json(path.read_text(encoding="utf-8"))
