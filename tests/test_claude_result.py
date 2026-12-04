import copy
from datetime import UTC, datetime

import pytest

from backstage_evals.agent import AgentOutput
from backstage_evals.claude_result import ClaudeResultError, claude_result
from backstage_evals.result import SCHEMA_VERSION, RunResult

STARTED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def usage(i, cc, cr, o):
    return {
        "inputTokens": i,
        "cacheCreationInputTokens": cc,
        "cacheReadInputTokens": cr,
        "outputTokens": o,
        "costUSD": 0.01,
    }


def make_json(**changes):
    data = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "duration_ms": 5000,
        "duration_api_ms": 4000,
        "num_turns": 3,
        "stop_reason": "end_turn",
        "terminal_reason": "completed",
        "total_cost_usd": 0.25,
        "usage": {"input_tokens": 999999, "output_tokens": 999999},
        "modelUsage": {
            "claude-big": usage(10, 20, 30, 40),
            "claude-small": usage(1, 2, 3, 4),
        },
        "permission_denials": [],
    }
    data.update(changes)
    return data


def make_output(data, problem="", exit_code=0):
    return AgentOutput(data, exit_code, "", STARTED, 1234, problem)


def build(data, **kwargs):
    return claude_result(
        make_output(data),
        run_id="run-1",
        case="case-a",
        arm="arm-a",
        repeat=2,
        **kwargs,
    )


def test_caller_arguments_are_keyword_only():
    with pytest.raises(TypeError):
        claude_result(make_output(make_json()), "run-1", "case-a", "arm-a", 1)


def test_maps_every_row_of_the_table():
    result = build(make_json())
    assert isinstance(result, RunResult)
    assert result.tokens.input == 11
    assert result.tokens.cache_creation == 22
    assert result.tokens.cache_read == 33
    assert result.tokens.output == 44
    assert result.turns == 3
    assert result.cost_usd == 0.25
    assert result.subtype == "success"
    assert result.stop_reason == "end_turn"
    assert result.terminal_reason == "completed"
    assert result.permission_denials == 0
    assert result.model == "claude-big"
    assert result.started_at == STARTED
    assert result.duration_ms == 1234
    assert (result.run_id, result.case, result.arm, result.repeat) == (
        "run-1",
        "case-a",
        "arm-a",
        2,
    )
    assert result.agent_role == "coder"
    assert result.runner == "claude-code"
    assert result.schema_version == SCHEMA_VERSION
    assert result.source_run_id is None
    assert result.passed is None
    assert result.valid is True
    assert result.invalid_reason is None
    assert result.details == {
        "models": ["claude-big", "claude-small"],
        "denied_tools": [],
        "is_error": False,
        "api_error_status": None,
        "claude_duration_ms": 5000,
        "claude_duration_api_ms": 4000,
        "final_message": None,
        "final_message_chars": None,
        "session_id": None,
    }


def test_session_id_string_is_kept_as_it_is():
    data = make_json(session_id="3f2a-Session_ID 1")
    assert build(data).details["session_id"] == "3f2a-Session_ID 1"


def test_session_id_missing_null_empty_or_not_a_string_is_none():
    assert build(make_json()).details["session_id"] is None
    for value in (None, "", 5, ["a"], {"a": "b"}, True):
        assert build(make_json(session_id=value)).details["session_id"] is None


def final_of(**changes):
    details = build(make_json(**changes)).details
    return details["final_message"], details["final_message_chars"]


def test_short_final_message_is_kept_whole():
    assert final_of(result="All done.") == ("All done.", 9)


def test_long_final_message_is_cut_to_4000_characters():
    message, chars = final_of(result="a" * 5000)
    assert message == "a" * 4000
    assert chars == 5000


def test_final_message_is_cut_by_characters_not_bytes():
    text = "a" * 3999 + "é" + "tail"
    message, chars = final_of(result=text)
    assert message == "a" * 3999 + "é"
    assert len(message) == 4000
    assert chars == len(text) == 4004


def test_empty_final_message_is_kept():
    assert final_of(result="") == ("", 0)


def test_final_message_missing_null_or_not_a_string_is_none():
    assert final_of() == (None, None)
    for value in (None, 5, ["a"], {"a": "b"}, True):
        assert final_of(result=value) == (None, None)


def test_invalid_record_has_no_details_even_with_a_result():
    data = make_json(result="text", modelUsage={})
    assert build(data).details is None


def test_role_and_runner_arguments():
    result = build(make_json(), agent_role="reviewer", runner="other")
    assert result.agent_role == "reviewer"
    assert result.runner == "other"


def test_usage_is_not_read():
    data = make_json()
    del data["usage"]
    assert build(data).tokens.output == 44


def test_model_tie_takes_first_alphabetically():
    data = make_json(
        modelUsage={"claude-b": usage(1, 1, 1, 1), "claude-a": usage(0, 0, 0, 4)}
    )
    result = build(data)
    assert result.model == "claude-a"
    assert result.details["models"] == ["claude-a", "claude-b"]


def test_absent_optional_fields():
    data = make_json()
    for key in ("stop_reason", "terminal_reason", "duration_ms", "duration_api_ms"):
        del data[key]
    result = build(data)
    assert result.stop_reason is None
    assert result.terminal_reason is None
    assert result.details["claude_duration_ms"] is None
    assert result.details["claude_duration_api_ms"] is None
    assert result.details["api_error_status"] is None
    assert build(make_json(stop_reason=None)).stop_reason is None


def test_api_error_status_is_kept():
    assert build(make_json(api_error_status=529)).details["api_error_status"] == 529


def test_permission_denials_count_names_only():
    secret = "/Users/someone/private/file.txt"
    denials = [
        {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": secret}},
        {
            "tool_name": "Write",
            "tool_use_id": "t2",
            "tool_input": {"file_path": secret},
        },
    ]
    result = build(make_json(permission_denials=denials))
    assert result.permission_denials == 2
    assert result.details["denied_tools"] == ["Bash", "Write"]
    assert secret not in result.model_dump_json()


def test_denied_tool_run_with_success_is_valid():
    denials = [{"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {}}]
    result = build(make_json(permission_denials=denials))
    assert result.valid is True
    assert result.subtype == "success"
    assert result.permission_denials > 0


def test_non_zero_exit_with_complete_json_is_valid():
    data = make_json(
        subtype="error_max_turns", is_error=True, terminal_reason="max_turns"
    )
    output = make_output(data, problem="exited with code 1", exit_code=1)
    result = claude_result(output, run_id="run-1", case="case-a", arm="arm-a", repeat=1)
    assert result.valid is True
    assert result.subtype == "error_max_turns"
    assert result.terminal_reason == "max_turns"
    assert result.tokens.output == 44
    assert result.details["is_error"] is True


def test_no_json_is_invalid_with_the_problem():
    output = make_output(None, problem="timed out after 5 seconds", exit_code=None)
    result = claude_result(output, run_id="run-1", case="case-a", arm="arm-a", repeat=1)
    assert result.valid is False
    assert result.invalid_reason == "timed out after 5 seconds"
    assert result.tokens.input == result.tokens.cache_creation == 0
    assert result.tokens.cache_read == result.tokens.output == 0
    assert result.turns == 0
    assert result.permission_denials == 0
    assert result.cost_usd == 0
    assert result.subtype == "no_result"
    assert result.stop_reason is None
    assert result.terminal_reason is None
    assert result.model == "unknown"
    assert result.details is None
    assert result.started_at == STARTED
    assert result.duration_ms == 1234


def test_empty_model_usage_keeps_what_the_json_has():
    data = make_json(
        modelUsage={},
        subtype="success",
        is_error=True,
        terminal_reason="aborted",
        stop_reason="stop_sequence",
        num_turns=1,
        total_cost_usd=0.5,
        permission_denials=[{"tool_name": "Bash"}],
    )
    result = build(data)
    assert result.valid is False
    assert result.invalid_reason == "no model usage reported"
    assert result.subtype == "success"
    assert result.stop_reason == "stop_sequence"
    assert result.terminal_reason == "aborted"
    assert result.turns == 1
    assert result.cost_usd == 0.5
    assert result.permission_denials == 0
    assert result.tokens.output == 0
    assert result.model == "unknown"
    assert result.details is None


def test_empty_model_usage_with_nothing_else():
    result = build({"modelUsage": {}})
    assert result.valid is False
    assert result.subtype == "no_result"
    assert result.turns == 0
    assert result.cost_usd == 0


@pytest.mark.parametrize(
    ("path", "mutate"),
    [
        ("modelUsage", lambda d: d.pop("modelUsage")),
        ("modelUsage", lambda d: d.update(modelUsage=[])),
        ("modelUsage.claude-big", lambda d: d["modelUsage"].update({"claude-big": 5})),
        ("num_turns", lambda d: d.pop("num_turns")),
        ("num_turns", lambda d: d.update(num_turns="3")),
        ("total_cost_usd", lambda d: d.pop("total_cost_usd")),
        ("total_cost_usd", lambda d: d.update(total_cost_usd="1")),
        ("subtype", lambda d: d.pop("subtype")),
        ("subtype", lambda d: d.update(subtype=3)),
        ("permission_denials", lambda d: d.pop("permission_denials")),
        ("permission_denials", lambda d: d.update(permission_denials=2)),
        (
            "permission_denials[0].tool_name",
            lambda d: d.update(permission_denials=[{"tool_input": {}}]),
        ),
    ],
)
def test_required_field_missing_or_wrong_type(path, mutate):
    data = make_json()
    mutate(data)
    with pytest.raises(ClaudeResultError) as info:
        build(data)
    assert str(info.value).startswith(f"{path}:")


@pytest.mark.parametrize(
    "key",
    ["inputTokens", "cacheCreationInputTokens", "cacheReadInputTokens", "outputTokens"],
)
@pytest.mark.parametrize("bad", ["missing", "7", None, True, 1.5])
def test_each_token_count_is_required(key, bad):
    data = make_json()
    if bad == "missing":
        del data["modelUsage"]["claude-small"][key]
    else:
        data["modelUsage"]["claude-small"][key] = bad
    with pytest.raises(ClaudeResultError) as info:
        build(data)
    assert str(info.value).startswith(f"modelUsage.claude-small.{key}:")


def test_error_is_a_value_error():
    assert issubclass(ClaudeResultError, ValueError)


def test_input_is_not_changed():
    data = make_json(permission_denials=[{"tool_name": "Bash", "tool_input": {}}])
    before = copy.deepcopy(data)
    output = make_output(data)
    claude_result(output, run_id="run-1", case="case-a", arm="arm-a", repeat=1)
    assert output.json == before
