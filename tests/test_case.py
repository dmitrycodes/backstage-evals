import hashlib
import re
from pathlib import Path

import pytest
import yaml

from backstage_evals.case import CaseFileError, load_case, load_cases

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
    with pytest.raises(CaseFileError) as error:
        load_case(write(tmp_path / "a.yaml", data))
    assert error.value.fields == (field,)


def test_unknown_field_names_the_field(tmp_path: Path) -> None:
    with pytest.raises(CaseFileError) as error:
        load_case(write(tmp_path / "a.yaml", {**VALID, "extra_field": 1}))
    assert error.value.fields == ("extra_field",)


@pytest.mark.parametrize(
    "commit",
    ["abc123", "0123456789abcdef0123456789abcdef0123456", "z" * 40, "A" * 40],
)
def test_bad_commit_names_the_field(tmp_path: Path, commit: str) -> None:
    with pytest.raises(CaseFileError) as error:
        load_case(write(tmp_path / "a.yaml", {**VALID, "starting_commit": commit}))
    assert error.value.fields == ("starting_commit",)


@pytest.mark.parametrize("field", ["name", "hidden_tests"])
@pytest.mark.parametrize("value", ["has space", "a/b", "..", "ü", ""])
def test_unsafe_name_names_the_field(tmp_path: Path, field: str, value: str) -> None:
    with pytest.raises(CaseFileError) as error:
        load_case(write(tmp_path / "a.yaml", {**VALID, field: value}))
    assert error.value.fields == (field,)


@pytest.mark.parametrize(
    "repository", ["no-slash", "owner/.hidden", "owner/-dash", "owner/_x", "/name"]
)
def test_bad_repository_names_the_field(tmp_path: Path, repository: str) -> None:
    with pytest.raises(CaseFileError) as error:
        load_case(write(tmp_path / "a.yaml", {**VALID, "repository": repository}))
    assert error.value.fields == ("repository",)


def test_non_mapping_file_is_rejected(tmp_path: Path) -> None:
    path = write(tmp_path / "a.yaml", ["a", "list"])
    with pytest.raises(CaseFileError, match="mapping") as error:
        load_case(path)
    assert error.value.path == path


def test_load_cases_loads_all_sorted(tmp_path: Path) -> None:
    write(tmp_path / "b.yaml", {**VALID, "name": "second"})
    write(tmp_path / "a.yaml", {**VALID, "name": "first"})
    (tmp_path / "README.md").write_text("not a case")
    assert [c.name for c in load_cases(tmp_path)] == ["first", "second"]


def test_load_cases_rejects_duplicate_names(tmp_path: Path) -> None:
    write(tmp_path / "a.yaml", VALID)
    write(tmp_path / "b.yaml", VALID)
    with pytest.raises(CaseFileError, match="duplicate case name") as error:
        load_cases(tmp_path)
    assert str(tmp_path / "a.yaml") in str(error.value)


def test_load_cases_on_empty_folder(tmp_path: Path) -> None:
    assert load_cases(tmp_path) == []


def test_error_names_the_file_for_every_kind_of_failure(tmp_path: Path) -> None:
    broken = tmp_path / "broken.yaml"
    broken.write_text("name: [unclosed", encoding="utf-8")
    not_utf8 = tmp_path / "binary.yaml"
    not_utf8.write_bytes(b"\xff\xfe\x00")
    wrong_type = write(tmp_path / "list.yaml", ["a"])
    bad_field = write(tmp_path / "field.yaml", {**VALID, "starting_commit": "abc"})
    for path in (broken, not_utf8, wrong_type, bad_field, tmp_path / "missing.yaml"):
        with pytest.raises(CaseFileError) as error:
            load_case(path)
        assert error.value.path == path
        assert str(path) in str(error.value)


def test_load_cases_field_error_names_the_file(tmp_path: Path) -> None:
    write(tmp_path / "good.yaml", {**VALID, "name": "good"})
    bad = write(tmp_path / "bad.yaml", {**VALID, "name": "bad name"})
    with pytest.raises(CaseFileError) as error:
        load_cases(tmp_path)
    assert error.value.path == bad
    assert str(bad) in str(error.value)
    assert error.value.fields == ("name",)


def test_load_cases_rejects_yml_files(tmp_path: Path) -> None:
    write(tmp_path / "good.yaml", {**VALID, "name": "good"})
    yml = write(tmp_path / "other.yml", {**VALID, "name": "other"})
    with pytest.raises(CaseFileError, match=r"\.yaml") as error:
        load_cases(tmp_path)
    assert error.value.path == yml
    assert str(yml) in str(error.value)


def test_cases_folder_has_no_manual_registration() -> None:
    cases = {case.name: case for case in load_cases()}
    case = cases["no-manual-registration"]
    assert case.repository == "dmitrycodes/backstage"
    assert case.starting_commit == "1a1bf220b2d8f1501377118980a1d07b220a074f"
    assert case.hidden_tests == "no-manual-registration"
    assert case.prompt.startswith("<!-- plan: no-manual-registration -->\n")


SPEC_HEADER_START = (
    "**Spec** (copied here from https://github.com/dmitrycodes/backstage-plans/"
)
# SHA-256 of no-manual-registration/SPEC.md at commit 7d05c3d3 of
# dmitrycodes/backstage-plans, trailing whitespace removed, computed outside the code.
SPEC_SHA256 = "1257201f7fbdce74a6088438da8859402ff03894b0a8feb257401b2b8b318bf3"


def test_no_manual_registration_prompt_holds_the_spec() -> None:
    cases = {case.name: case for case in load_cases()}
    prompt = cases["no-manual-registration"].prompt
    assert prompt.startswith("<!-- plan: no-manual-registration -->\n")
    assert (
        "\n**Done when** the acceptance criteria 1–15 in the spec above pass.\n"
        in prompt
    )
    assert prompt.endswith("Deliver as one pull request that closes this issue.\n")

    lines = prompt.split("\n")
    header = [i for i, line in enumerate(lines) if line.startswith("**Spec**")]
    assert len(header) == 1
    assert lines[header[0]].startswith(SPEC_HEADER_START)
    links = [
        line
        for i, line in enumerate(lines)
        if re.search(r"\]\([^)]*backstage-plans", line) and i != header[0]
    ]
    assert links == []

    start = header[0] + 2
    end = lines.index(
        "**Done when** the acceptance criteria 1–15 in the spec above pass."
    )
    assert lines[header[0] + 1] == ""
    assert lines[end - 1] == ""
    spec = "\n".join(lines[start : end - 1]).rstrip()
    assert hashlib.sha256(spec.encode()).hexdigest() == SPEC_SHA256
