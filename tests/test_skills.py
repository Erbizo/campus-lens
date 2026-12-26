"""Skills are text: this only checks what can break without anyone noticing."""

import json
import re
from pathlib import Path

import pytest
from mcp import Client

from mcp_server import campus_server

CLAUDE = Path(__file__).resolve().parents[1] / ".claude"
# Only the project's own: the user may add more (see the user guide).
NAMES = (
    "sync", "courses", "whats-new", "assignments", "due-soon", "grades", "attendance"
)
SKILLS = {
    name: (CLAUDE / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
    for name in NAMES
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_only_the_user_can_start_sync() -> None:
    user_only = {
        name
        for name, text in SKILLS.items()
        if "\ndisable-model-invocation: true\n" in text.split("---")[1]
    }
    assert user_only == {"sync"}


@pytest.mark.anyio
async def test_the_tools_they_mention_exist() -> None:
    async with Client(campus_server.mcp) as client:
        tools = {t.name for t in (await client.list_tools()).tools}
    for name, text in SKILLS.items():
        mentioned = set(re.findall(r"mcp__campus__(\w+)", text))
        assert mentioned and mentioned <= tools, name


def test_no_skill_runs_a_terminal_command() -> None:
    """On Windows without Git they run in PowerShell, where `date '+%A'` fails."""
    for name, text in SKILLS.items():
        assert "!`" not in text and "Bash(" not in text, name


def test_installing_an_update_always_asks_for_permission() -> None:
    settings = json.loads((CLAUDE / "settings.json").read_text(encoding="utf-8"))
    assert "mcp__campus__install_update" in settings["permissions"]["ask"]


def test_the_update_notice_needs_no_shell() -> None:
    """On Windows without Git, hooks written for bash run in PowerShell and fail."""
    settings = json.loads((CLAUDE / "settings.json").read_text(encoding="utf-8"))
    (group,) = settings["hooks"]["SessionStart"]
    (hook,) = group["hooks"]
    assert hook["command"] == "uv" and hook["args"][-2:] == ["-m", "campus.updates"]


def test_browser_and_desktop_stay_blocked() -> None:
    settings = json.loads((CLAUDE / "settings.json").read_text(encoding="utf-8"))
    assert {
        "mcp__Claude_Browser__*",
        "mcp__claude-in-chrome__*",
        "mcp__computer-use__*",
    } <= set(settings["permissions"]["deny"])
