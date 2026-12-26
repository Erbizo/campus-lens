"""An update in the middle of a chat, with the real server in a copy of the project."""

import shutil
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
SERVER = "mcp_server/campus_server.py"
NEW_TOOL = '''
@mcp.tool()
def brand_new() -> str:
    return "I am new"


if __name__ == "__main__":'''


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    for folder in ("campus", "mcp_server"):
        shutil.copytree(
            ROOT / folder, tmp_path / folder, ignore=shutil.ignore_patterns("__pycache__")
        )
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    return tmp_path


def edit(file: Path, old: str, new: str) -> None:
    text = file.read_text(encoding="utf-8")
    assert old in text
    file.write_text(text.replace(old, new, 1), encoding="utf-8")


def raise_version(copy: Path) -> None:
    text = (copy / "pyproject.toml").read_text(encoding="utf-8")
    version = text.split('version = "')[1].split('"')[0]
    edit(copy / "pyproject.toml", f'version = "{version}"', 'version = "99.0.0"')


def chat(copy: Path) -> Client:
    command = StdioServerParameters(
        command=sys.executable, args=["-m", "mcp_server.campus_server"], cwd=copy
    )
    return Client(stdio_client(command))


async def ask(client: Client, tool: str) -> str:
    result = await client.call_tool(tool, {"version": "1.0.0"} if "skip" in tool else {})
    return "\n".join(c.text for c in result.content)


@pytest.mark.anyio
async def test_an_open_chat_uses_the_new_version(copy: Path) -> None:
    async with chat(copy) as client:
        before = {t.name for t in (await client.list_tools()).tools}
        assert "sync_campus" in before
        assert "99.0.0" not in await ask(client, "skip_update")

        edit(copy / SERVER, '\nif __name__ == "__main__":', NEW_TOOL)
        edit(copy / SERVER, "will not be offered again", "is skipped, says the new code")
        raise_version(copy)

        answer = await ask(client, "skip_update")
        assert "says the new code" in answer and "already uses campus-lens 99.0.0" in answer
        assert "99.0.0" not in await ask(client, "skip_update")  # said only once
        assert await ask(client, "brand_new") == "I am new"
        after = {t.name for t in (await client.list_tools()).tools}
        assert after == before | {"brand_new"}


@pytest.mark.anyio
@pytest.mark.parametrize("problem", ["new library", "broken code"])
async def test_if_it_cannot_be_loaded_the_old_one_keeps_working(
    copy: Path, problem: str
) -> None:
    async with chat(copy) as client:
        await ask(client, "skip_update")
        if problem == "new library":
            edit(copy / "pyproject.toml", "dependencies = [", 'dependencies = [\n    "x",')
        else:
            edit(copy / "campus" / "models.py", "import", "import does_not_exist\nimport")
        raise_version(copy)
        answer = await ask(client, "skip_update")
        assert "open a new chat" in answer and "will not be offered again" in answer
        assert "will not be offered again" in await ask(client, "skip_update")
