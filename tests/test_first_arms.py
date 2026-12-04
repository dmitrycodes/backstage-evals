import os
from pathlib import Path

import pytest

from backstage_evals.arm import Arm, load_arms

SOURCE = "dmitrycodes/backstage"
SKILL = ".agents/skills/run-browser-tests/SKILL.md"
COMMITS = {
    "agents-phase-0": "1a1bf220b2d8f1501377118980a1d07b220a074f",
    "agents-after-pr-13": "f3f2f11ece5eeeda1fc7280ea5f788f469aaab48",
}
PATHS = {
    "agents-phase-0": {"AGENTS.md", "CLAUDE.md"},
    "agents-after-pr-13": {
        "AGENTS.md",
        "CLAUDE.md",
        SKILL,
        ".claude/skills",
    },
}


@pytest.fixture(scope="module")
def arms() -> dict[str, Arm]:
    return {arm.name: arm for arm in load_arms()}


def overlay_paths(overlay: Path) -> set[str]:
    found = set()
    for current, dirs, files in os.walk(overlay):  # does not follow links
        for entry in dirs + files:
            path = Path(current) / entry
            if path.is_symlink() or path.is_file():
                found.add(path.relative_to(overlay).as_posix())
    return found


def test_the_two_arms_are_loaded(arms: dict[str, Arm]) -> None:
    assert sorted(arms) == ["agents-after-pr-13", "agents-phase-0"]


@pytest.mark.parametrize("name", sorted(COMMITS))
def test_readme_names_source_and_commit(arms: dict[str, Arm], name: str) -> None:
    readme = (arms[name].folder / "README.md").read_text()
    assert SOURCE in readme
    assert COMMITS[name] in readme


@pytest.mark.parametrize("name", sorted(PATHS))
def test_overlay_holds_exactly_the_listed_paths(
    arms: dict[str, Arm], name: str
) -> None:
    overlay = arms[name].overlay
    assert overlay is not None
    assert overlay_paths(overlay) == PATHS[name]


def test_claude_skills_is_a_link_to_agents_skills(arms: dict[str, Arm]) -> None:
    overlay = arms["agents-after-pr-13"].overlay
    assert overlay is not None
    link = overlay / ".claude/skills"
    assert link.is_symlink()
    assert os.readlink(link) == "../.agents/skills"


def test_skill_example_does_not_name_a_solution_test(arms: dict[str, Arm]) -> None:
    overlay = arms["agents-after-pr-13"].overlay
    assert overlay is not None
    text = (overlay / SKILL).read_text()
    assert "AC3" not in text
    assert (
        "yarn playwright test --grep 'App should render the welcome page' --retries=0"
        in text
    )
