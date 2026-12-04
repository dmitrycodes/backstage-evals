"""Map what `claude -p --output-format json` printed to a run result record.

This is the adapter for one runner, Claude Code. Another runner gets its own
adapter that returns the same `RunResult`. Nothing here writes a file, starts an
agent or grades.
"""

from typing import Any

from backstage_evals.agent import AgentOutput
from backstage_evals.result import SCHEMA_VERSION, AgentRole, RunResult, Tokens

TOKEN_FIELDS = (
    ("input", "inputTokens"),
    ("cache_creation", "cacheCreationInputTokens"),
    ("cache_read", "cacheReadInputTokens"),
    ("output", "outputTokens"),
)

# The agent's last message is kept up to this many characters (not bytes).
FINAL_MESSAGE_LIMIT = 4000


class ClaudeResultError(ValueError):
    """A field this adapter requires is missing or has the wrong type.

    The message names the path of the field, such as `modelUsage.x.outputTokens`.
    """


def _describe(value: Any) -> str:
    return "missing" if value is _MISSING else f"got {type(value).__name__}"


_MISSING = object()


def _count(data: dict[str, Any], key: str, path: str) -> int:
    value = data.get(key, _MISSING)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ClaudeResultError(
            f"{path}: expected a non-negative integer, {_describe(value)}"
        )
    return value


def _optional_str(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ClaudeResultError(f"{key}: expected a string, got {type(value).__name__}")
    return value


def _optional_int(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise ClaudeResultError(
            f"{key}: expected an integer, got {type(value).__name__}"
        )
    return value


def _number(data: dict[str, Any], key: str) -> float:
    value = data.get(key, _MISSING)
    if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
        raise ClaudeResultError(
            f"{key}: expected a non-negative number, {_describe(value)}"
        )
    return value


def _string(data: dict[str, Any], key: str) -> str:
    value = data.get(key, _MISSING)
    if not isinstance(value, str):
        raise ClaudeResultError(f"{key}: expected a string, {_describe(value)}")
    return value


def _model_usage(data: dict[str, Any]) -> dict[str, dict[str, int]]:
    usage = data.get("modelUsage", _MISSING)
    if not isinstance(usage, dict):
        raise ClaudeResultError(f"modelUsage: expected an object, {_describe(usage)}")
    counts: dict[str, dict[str, int]] = {}
    for name, entry in usage.items():
        if not isinstance(entry, dict):
            raise ClaudeResultError(
                f"modelUsage.{name}: expected an object, got {type(entry).__name__}"
            )
        counts[name] = {
            field: _count(entry, key, f"modelUsage.{name}.{key}")
            for field, key in TOKEN_FIELDS
        }
    return counts


def _denied_tools(data: dict[str, Any]) -> list[str]:
    denials = data.get("permission_denials", _MISSING)
    if not isinstance(denials, list):
        raise ClaudeResultError(
            f"permission_denials: expected a list, {_describe(denials)}"
        )
    tools = []
    for index, entry in enumerate(denials):
        path = f"permission_denials[{index}]"
        if not isinstance(entry, dict):
            raise ClaudeResultError(
                f"{path}: expected an object, got {type(entry).__name__}"
            )
        name = entry.get("tool_name", _MISSING)
        if not isinstance(name, str):
            raise ClaudeResultError(
                f"{path}.tool_name: expected a string, {_describe(name)}"
            )
        tools.append(name)
    return tools


def _invalid(
    output: AgentOutput, base: dict[str, Any], reason: str, **found: Any
) -> RunResult:
    """An invalid record: zero counts, `found` overriding the empty defaults."""
    fields: dict[str, Any] = {
        "turns": 0,
        "cost_usd": 0,
        "subtype": "no_result",
        "stop_reason": None,
        "terminal_reason": None,
    }
    fields.update(found)
    return RunResult(
        **base,
        **fields,
        model="unknown",
        started_at=output.started_at,
        duration_ms=output.duration_ms,
        tokens=Tokens(input=0, cache_creation=0, cache_read=0, output=0),
        permission_denials=0,
        valid=False,
        invalid_reason=reason,
        details=None,
    )


def claude_result(
    output: AgentOutput,
    *,
    run_id: str,
    case: str,
    arm: str,
    repeat: int,
    agent_role: AgentRole = "coder",
    runner: str = "claude-code",
) -> RunResult:
    """Build the run result record for one Claude Code run.

    Token counts are summed over every model in `modelUsage`; `usage` covers
    the main model only and is not read. Raises ClaudeResultError, a
    ValueError, naming the field path when a required field is missing or has
    the wrong type. Does not change `output` or write anything.
    """
    base: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "agent_role": agent_role,
        "runner": runner,
        "case": case,
        "arm": arm,
        "repeat": repeat,
    }
    data = output.json
    if data is None:
        return _invalid(output, base, output.problem)

    per_model = _model_usage(data)
    if not per_model:
        # The JSON is there but nothing ran, such as a failed login. Take what
        # is present; none of it is required.
        return _invalid(
            output,
            base,
            "no model usage reported",
            turns=_optional_int(data, "num_turns") or 0,
            cost_usd=_number(data, "total_cost_usd")
            if data.get("total_cost_usd") is not None
            else 0,
            subtype=_optional_str(data, "subtype") or "no_result",
            stop_reason=_optional_str(data, "stop_reason"),
            terminal_reason=_optional_str(data, "terminal_reason"),
        )

    turns = _count(data, "num_turns", "num_turns")
    cost_usd = _number(data, "total_cost_usd")
    subtype = _string(data, "subtype")
    denied = _denied_tools(data)
    final = data.get("result")
    if not isinstance(final, str):
        final = None

    session_id = data.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        session_id = None

    sums = {
        field: sum(model[field] for model in per_model.values())
        for field, _ in TOKEN_FIELDS
    }
    # The largest total wins; on a tie the first name alphabetically.
    model = min(per_model, key=lambda name: (-sum(per_model[name].values()), name))

    return RunResult(
        **base,
        model=model,
        started_at=output.started_at,
        duration_ms=output.duration_ms,
        turns=turns,
        tokens=Tokens(**sums),
        subtype=subtype,
        stop_reason=_optional_str(data, "stop_reason"),
        terminal_reason=_optional_str(data, "terminal_reason"),
        permission_denials=len(denied),
        cost_usd=cost_usd,
        valid=True,
        invalid_reason=None,
        details={
            "models": sorted(per_model),
            "denied_tools": denied,
            "is_error": data.get("is_error"),
            "api_error_status": data.get("api_error_status"),
            "claude_duration_ms": data.get("duration_ms"),
            "claude_duration_api_ms": data.get("duration_api_ms"),
            "final_message": None if final is None else final[:FINAL_MESSAGE_LIMIT],
            "final_message_chars": None if final is None else len(final),
            "session_id": session_id,
        },
    )
