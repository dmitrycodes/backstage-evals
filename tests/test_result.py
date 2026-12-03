import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from backstage_evals.result import RunResult, read_result, write_result


def example(**overrides):
    data = {
        "schema_version": 1,
        "run_id": "run-0001",
        "agent_role": "coder",
        "runner": "example-runner",
        "model": "example-model",
        "case": "example-case",
        "arm": "example-arm",
        "repeat": 1,
        "started_at": "2026-01-02T03:04:05Z",
        "duration_ms": 1234,
        "turns": 3,
        "tokens": {"input": 10, "cache_creation": 20, "cache_read": 30, "output": 5},
        "subtype": "success",
        "stop_reason": "end_turn",
        "terminal_reason": "completed",
        "permission_denials": 0,
        "cost_usd": 0.12,
        "valid": True,
        "details": {"diff": "example", "files": [1, 2]},
    }
    data.update(overrides)
    return data


def test_round_trip_equals_original(tmp_path):
    record = RunResult.model_validate(example())
    path = write_result(record, tmp_path)
    assert read_result(path) == record


def test_round_trip_with_optional_fields(tmp_path):
    record = RunResult.model_validate(
        example(source_run_id="run-0000", valid=False, invalid_reason="example")
    )
    assert read_result(write_result(record, tmp_path)) == record


def test_optional_fields_default_empty():
    record = RunResult.model_validate(example())
    assert record.source_run_id is None
    assert record.passed is None
    assert record.invalid_reason is None


def test_total_input_is_computed_not_stored(tmp_path):
    record = RunResult.model_validate(example())
    assert record.tokens.total_input == 60
    stored = json.loads(write_result(record, tmp_path).read_text())
    assert "total_input" not in stored["tokens"]


def test_total_input_cannot_be_supplied():
    tokens = {"input": 1, "cache_creation": 1, "cache_read": 1, "output": 1}
    with pytest.raises(ValidationError) as error:
        RunResult.model_validate(example(tokens={**tokens, "total_input": 99}))
    assert error_locations(error) == [("tokens", "total_input")]


@pytest.mark.parametrize("role", ["coder", "reviewer", "chat", "spec"])
def test_allowed_roles(role):
    assert RunResult.model_validate(example(agent_role=role)).agent_role == role


def error_locations(error):
    return [e["loc"] for e in error.value.errors()]


def test_role_outside_allowed_fails_pointing_at_field(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(example(agent_role="planner")))
    with pytest.raises(ValidationError) as error:
        read_result(path)
    assert error_locations(error) == [("agent_role",)]


TOKEN_FIELDS = ["input", "cache_creation", "cache_read", "output"]
REQUIRED_TOP_LEVEL = [
    "schema_version",
    "run_id",
    "agent_role",
    "runner",
    "model",
    "case",
    "arm",
    "repeat",
    "started_at",
    "duration_ms",
    "turns",
    "tokens",
    "subtype",
    "stop_reason",
    "terminal_reason",
    "permission_denials",
    "cost_usd",
    "valid",
]


@pytest.mark.parametrize("field", REQUIRED_TOP_LEVEL)
def test_missing_required_field_points_at_it(tmp_path, field):
    data = example()
    del data[field]
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValidationError) as error:
        read_result(path)
    assert error_locations(error) == [(field,)]


@pytest.mark.parametrize("field", TOKEN_FIELDS)
def test_missing_token_count_points_at_it(tmp_path, field):
    data = example()
    del data["tokens"][field]
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValidationError) as error:
        read_result(path)
    assert error_locations(error) == [("tokens", field)]


def test_every_field_without_a_default_is_tested():
    required = {name for name, f in RunResult.model_fields.items() if f.is_required()}
    assert required == set(REQUIRED_TOP_LEVEL)


def test_unknown_schema_version_is_rejected_naming_it(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(example(schema_version=99)))
    with pytest.raises(ValidationError, match="unknown schema version 99") as error:
        read_result(path)
    assert error_locations(error) == [("schema_version",)]


@pytest.mark.parametrize("repeat", [0, -1])
def test_repeat_starts_at_one(repeat):
    with pytest.raises(ValidationError) as error:
        RunResult.model_validate(example(repeat=repeat))
    assert error_locations(error) == [("repeat",)]


def test_repeat_one_is_accepted():
    assert RunResult.model_validate(example(repeat=1)).repeat == 1


def test_write_does_not_replace_existing_file(tmp_path):
    first = RunResult.model_validate(example())
    path = write_result(first, tmp_path)
    before = path.read_text()
    second = RunResult.model_validate(example(model="another-model"))
    with pytest.raises(FileExistsError, match="run-0001"):
        write_result(second, tmp_path)
    assert path.read_text() == before


def test_invalid_run_needs_reason():
    with pytest.raises(ValidationError, match="invalid_reason"):
        RunResult.model_validate(example(valid=False))
    with pytest.raises(ValidationError, match="invalid_reason"):
        RunResult.model_validate(example(invalid_reason="example"))


def test_passed_can_be_set_once_graded():
    assert RunResult.model_validate(example(passed=False)).passed is False


def test_start_time_is_normalised_to_utc():
    local = timezone(timedelta(hours=5))
    record = RunResult.model_validate(
        example(started_at=datetime(2026, 1, 2, 8, 4, 5, tzinfo=local))
    )
    assert record.started_at == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert record.started_at.utcoffset() == timedelta(0)


def test_start_time_without_zone_is_rejected():
    with pytest.raises(ValidationError) as error:
        RunResult.model_validate(example(started_at="2026-01-02T03:04:05"))
    assert error_locations(error) == [("started_at",)]


@pytest.mark.parametrize(
    "details", [None, 1, "text", [1, {"a": None}], {"a": {"b": 2}}]
)
def test_details_accepts_any_json(tmp_path, details):
    record = RunResult.model_validate(example(details=details))
    assert read_result(write_result(record, tmp_path)).details == details


def test_run_id_cannot_escape_directory():
    with pytest.raises(ValidationError) as error:
        RunResult.model_validate(example(run_id="../evil"))
    assert error_locations(error) == [("run_id",)]


def test_default_directory_is_ignored_raw_results(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = write_result(RunResult.model_validate(example()))
    assert path.parent.as_posix() == "results/raw"
