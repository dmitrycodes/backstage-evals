from pathlib import Path

import pytest

from backstage_evals.arm import Arm, ArmError, load_arm, load_arms


def make_arm(root: Path, name: str, overlay: bool = False) -> Path:
    folder = root / name
    folder.mkdir()
    (folder / "README.md").write_text("A made-up arm.")
    if overlay:
        (folder / "overlay").mkdir()
    return folder


def test_loads_arm_with_overlay(tmp_path: Path) -> None:
    folder = make_arm(tmp_path, "made-up.arm_1", overlay=True)
    arm = load_arm("made-up.arm_1", tmp_path)
    assert arm == Arm("made-up.arm_1", folder, folder / "overlay")


def test_arm_without_overlay_loads(tmp_path: Path) -> None:
    folder = make_arm(tmp_path, "baseline")
    arm = load_arm("baseline", tmp_path)
    assert arm.overlay is None
    assert arm.folder == folder


@pytest.mark.parametrize(
    "name", ["has space", "a/b", "..", ".", ".hidden", "-x", "_x", "ü", ""]
)
def test_unsafe_name_is_rejected(tmp_path: Path, name: str) -> None:
    with pytest.raises(ArmError) as error:
        load_arm(name, tmp_path)
    assert error.value.name == name
    assert error.value.path == tmp_path / name


def test_missing_folder_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ArmError) as error:
        load_arm("absent", tmp_path)
    assert error.value.name == "absent"
    assert error.value.path == tmp_path / "absent"


def test_missing_readme_is_rejected(tmp_path: Path) -> None:
    folder = make_arm(tmp_path, "no-readme")
    (folder / "README.md").unlink()
    with pytest.raises(ArmError) as error:
        load_arm("no-readme", tmp_path)
    assert error.value.name == "no-readme"
    assert error.value.path == folder / "README.md"


def test_overlay_that_is_a_file_is_rejected(tmp_path: Path) -> None:
    folder = make_arm(tmp_path, "odd")
    (folder / "overlay").write_text("not a folder")
    with pytest.raises(ArmError) as error:
        load_arm("odd", tmp_path)
    assert error.value.path == folder / "overlay"


def test_arm_must_be_named_like_its_folder(tmp_path: Path) -> None:
    folder = make_arm(tmp_path, "real")
    with pytest.raises(ArmError) as error:
        Arm("other", folder, None)
    assert error.value.name == "other"
    assert error.value.path == folder


def test_load_arms_sorted_and_ignores_files(tmp_path: Path) -> None:
    make_arm(tmp_path, "b")
    make_arm(tmp_path, "a", overlay=True)
    make_arm(tmp_path, "C")
    (tmp_path / "README.md").write_text("not an arm")
    assert [a.name for a in load_arms(tmp_path)] == ["C", "a", "b"]


def test_load_arms_on_empty_folder(tmp_path: Path) -> None:
    assert load_arms(tmp_path) == []


def test_load_arms_error_names_the_bad_arm(tmp_path: Path) -> None:
    make_arm(tmp_path, "good")
    bad = make_arm(tmp_path, "bad")
    (bad / "README.md").unlink()
    with pytest.raises(ArmError) as error:
        load_arms(tmp_path)
    assert error.value.name == "bad"
    assert error.value.path == bad / "README.md"


@pytest.mark.parametrize("kind", ["dir", "file", "link"])
@pytest.mark.parametrize("depth", ["", "a/b"])
def test_git_entry_at_any_depth_is_rejected(
    tmp_path: Path, kind: str, depth: str
) -> None:
    overlay = make_arm(tmp_path, "x", overlay=True) / "overlay"
    parent = overlay / depth
    parent.mkdir(parents=True, exist_ok=True)
    entry = parent / ".git"
    if kind == "dir":
        entry.mkdir()
    elif kind == "file":
        entry.write_text("gitdir: elsewhere")
    else:
        (parent / "target").write_text("")
        entry.symlink_to("target")
    with pytest.raises(ArmError) as error:
        load_arm("x", tmp_path)
    assert error.value.name == "x"
    assert error.value.path == entry


def test_absolute_symlink_is_rejected(tmp_path: Path) -> None:
    overlay = make_arm(tmp_path, "x", overlay=True) / "overlay"
    (overlay / "inside").mkdir()
    link = overlay / "link"
    link.symlink_to(overlay / "inside")  # absolute, though it stays inside
    with pytest.raises(ArmError) as error:
        load_arm("x", tmp_path)
    assert error.value.name == "x"
    assert error.value.path == link


def test_symlink_pointing_outside_is_rejected(tmp_path: Path) -> None:
    overlay = make_arm(tmp_path, "x", overlay=True) / "overlay"
    (overlay / "d").mkdir()
    link = overlay / "d" / "link"
    link.symlink_to("../../README.md")
    with pytest.raises(ArmError) as error:
        load_arm("x", tmp_path)
    assert error.value.name == "x"
    assert error.value.path == link


def test_symlink_chain_leaving_the_overlay_is_rejected(tmp_path: Path) -> None:
    overlay = make_arm(tmp_path, "x", overlay=True) / "overlay"
    (overlay / "one").symlink_to("two")
    (overlay / "two").symlink_to("../README.md")
    with pytest.raises(ArmError) as error:
        load_arm("x", tmp_path)
    assert error.value.path in {overlay / "one", overlay / "two"}


def test_symlink_staying_inside_is_accepted(tmp_path: Path) -> None:
    overlay = make_arm(tmp_path, "x", overlay=True) / "overlay"
    (overlay / ".agents" / "skills").mkdir(parents=True)
    (overlay / ".claude").mkdir()
    (overlay / ".claude" / "skills").symlink_to("../.agents/skills")
    assert load_arm("x", tmp_path).overlay == overlay
