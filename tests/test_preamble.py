from pathlib import Path

import pytest

from backstage_evals.preamble import (
    PREAMBLE_PATH,
    Preamble,
    PreambleError,
    load_preamble,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_apply_joins_text_blank_line_and_prompt() -> None:
    preamble = Preamble("Some text.", "0" * 64)
    prompt = "Line one\nLine two: café ✓\n\nLine four\n"
    assert preamble.apply(prompt) == "Some text." + "\n\n" + prompt


def test_hash_matches_known_value(tmp_path: Path) -> None:
    path = tmp_path / "p.md"
    path.write_text("abc\n", encoding="utf-8")
    preamble = load_preamble(path)
    assert preamble.text == "abc"
    assert (
        preamble.sha256
        == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_crlf_and_trailing_blank_lines_give_same_text_and_hash(tmp_path: Path) -> None:
    unix = tmp_path / "unix.md"
    unix.write_bytes("one\ntwo\n".encode())
    windows = tmp_path / "windows.md"
    windows.write_bytes("one\r\ntwo\r\n\r\n  \r\n\r\n".encode())
    assert load_preamble(unix) == load_preamble(windows)
    assert load_preamble(unix).text == "one\ntwo"


def test_changing_one_character_changes_the_hash(tmp_path: Path) -> None:
    first = tmp_path / "first.md"
    first.write_text("Skip the push.\n", encoding="utf-8")
    second = tmp_path / "second.md"
    second.write_text("Skip the pusg.\n", encoding="utf-8")
    assert load_preamble(first).sha256 != load_preamble(second).sha256


def test_missing_path_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "missing.md"
    with pytest.raises(PreambleError) as error:
        load_preamble(path)
    assert error.value.path == path
    assert str(path) in str(error.value)
    assert "does not exist" in str(error.value)


def test_folder_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(PreambleError) as error:
        load_preamble(tmp_path)
    assert error.value.path == tmp_path
    assert str(tmp_path) in str(error.value)
    assert "not a file" in str(error.value)


@pytest.mark.parametrize("content", ["", " \n\t\r\n\n"])
def test_empty_or_whitespace_file_is_rejected(tmp_path: Path, content: str) -> None:
    path = tmp_path / "empty.md"
    path.write_bytes(content.encode())
    with pytest.raises(PreambleError) as error:
        load_preamble(path)
    assert error.value.path == path
    assert str(path) in str(error.value)
    assert "empty" in str(error.value)


def test_real_preamble_loads_with_default_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(REPO_ROOT)
    assert PREAMBLE_PATH == Path("preamble.md")
    preamble = load_preamble()
    assert preamble.text
    assert "\n" not in preamble.text
    assert "gh" in preamble.text
    assert "git push" in preamble.text
    assert "evaluat" not in preamble.text.lower()
    assert (REPO_ROOT / "preamble.md").read_text(encoding="utf-8") == (
        preamble.text + "\n"
    )
