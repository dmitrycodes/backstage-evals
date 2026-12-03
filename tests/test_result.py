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
        "extra": {"diff": "example", "files": [1, 2]},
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
    with pytest.raises(ValidationError, match="total_input"):
        RunResult.model_validate(example(tokens={**tokens, "total_input": 99}))


@pytest.mark.parametrize("role", ["coder", "reviewer", "chat", "spec"])
def test_allowed_roles(role):
    assert RunResult.model_validate(example(agent_role=role)).agent_role == role


def test_role_outside_allowed_fails_naming_field(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(example(agent_role="planner")))
    with pytest.raises(ValidationError, match="agent_role"):
        read_result(path)


@pytest.mark.parametrize("field", ["run_id", "runner", "model", "case", "arm", "turns"])
def test_missing_common_field_fails_naming_field(tmp_path, field):
    data = example()
    del data[field]
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValidationError, match=field):
        read_result(path)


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
    with pytest.raises(ValidationError, match="started_at"):
        RunResult.model_validate(example(started_at="2026-01-02T03:04:05"))


@pytest.mark.parametrize("extra", [None, 1, "text", [1, {"a": None}], {"a": {"b": 2}}])
def test_extra_accepts_any_json(tmp_path, extra):
    record = RunResult.model_validate(example(extra=extra))
    assert read_result(write_result(record, tmp_path)).extra == extra


def test_run_id_cannot_escape_directory():
    with pytest.raises(ValidationError, match="run_id"):
        RunResult.model_validate(example(run_id="../evil"))


def test_default_directory_is_ignored_raw_results(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = write_result(RunResult.model_validate(example()))
    assert path.parent.as_posix() == "results/raw"
