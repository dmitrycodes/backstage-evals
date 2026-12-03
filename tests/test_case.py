from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from backstage_evals.case import load_case, load_cases

VALID = {
    "name": "made-up.case_1",
    "prompt": "Add a made-up page.\n\nSecond line.",
    "repository": "some-owner/some.repo",
    "starting_commit": "0123456789abcdef0123456789abcdef01234567",
    "hidden_tests": "made-up-tests_1.0",
}


def write(path: Path, data: object) -> Path:
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_loads_valid_case(tmp_path: Path) -> None:
    case = load_case(write(tmp_path / "a.yaml", VALID))
    assert case.name == "made-up.case_1"
    assert case.prompt == "Add a made-up page.\n\nSecond line."
    assert case.starting_commit == VALID["starting_commit"]


@pytest.mark.parametrize("field", list(VALID))
def test_missing_field_names_the_field(tmp_path: Path, field: str) -> None:
    data = {k: v for k, v in VALID.items() if k != field}
    with pytest.raises(ValidationError, match=field):
        load_case(write(tmp_path / "a.yaml", data))


def test_unknown_field_names_the_field(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="extra_field"):
        load_case(write(tmp_path / "a.yaml", {**VALID, "extra_field": 1}))


@pytest.mark.parametrize(
    "commit",
    ["abc123", "0123456789abcdef0123456789abcdef0123456", "z" * 40, "A" * 40],
)
def test_bad_commit_names_the_field(tmp_path: Path, commit: str) -> None:
    with pytest.raises(ValidationError, match="starting_commit"):
        load_case(write(tmp_path / "a.yaml", {**VALID, "starting_commit": commit}))


@pytest.mark.parametrize("field", ["name", "hidden_tests"])
@pytest.mark.parametrize("value", ["has space", "a/b", "..", "ü", ""])
def test_unsafe_name_names_the_field(tmp_path: Path, field: str, value: str) -> None:
    with pytest.raises(ValidationError, match=field):
        load_case(write(tmp_path / "a.yaml", {**VALID, field: value}))


def test_bad_repository_names_the_field(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="repository"):
        load_case(write(tmp_path / "a.yaml", {**VALID, "repository": "no-slash"}))


def test_non_mapping_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="mapping"):
        load_case(write(tmp_path / "a.yaml", ["a", "list"]))


def test_load_cases_loads_all_sorted(tmp_path: Path) -> None:
    write(tmp_path / "b.yaml", {**VALID, "name": "second"})
    write(tmp_path / "a.yaml", {**VALID, "name": "first"})
    (tmp_path / "README.md").write_text("not a case")
    assert [c.name for c in load_cases(tmp_path)] == ["first", "second"]


def test_load_cases_rejects_duplicate_names(tmp_path: Path) -> None:
    write(tmp_path / "a.yaml", VALID)
    write(tmp_path / "b.yaml", VALID)
    with pytest.raises(ValueError, match="duplicate case name"):
        load_cases(tmp_path)


def test_load_cases_on_empty_folder(tmp_path: Path) -> None:
    assert load_cases(tmp_path) == []
