"""Skills are text: this only checks what can break without anyone noticing."""

import json
import re
from pathlib import Path

import pytest
from mcp import Client

from mcp_server import campus_server

CLAUDE = Path(__file__).resolve().parents[1] / ".claude"
SKILLS = {
    path.parent.name: path.read_text(encoding="utf-8")
    for path in (CLAUDE / "skills").glob("*/SKILL.md")
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_only_the_user_can_start_sync() -> None:
    assert set(SKILLS) == {"sync", "whats-new", "assignments", "due-soon"}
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


def test_browser_and_desktop_stay_blocked() -> None:
    settings = json.loads((CLAUDE / "settings.json").read_text(encoding="utf-8"))
    assert {
        "mcp__Claude_Browser__*",
        "mcp__claude-in-chrome__*",
        "mcp__computer-use__*",
    } <= set(settings["permissions"]["deny"])
