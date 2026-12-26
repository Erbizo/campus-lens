"""The server Claude Code talks to: passes every request to `campus_server`.

After an update it loads `campus_server` again, so the chats already open use the new
version without restarting. Claude Code reloads skills and settings by itself.
"""

import importlib
import sys
from types import ModuleType
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, TextContent, Tool

from campus import updates

IN_USE = (
    "This chat already uses campus-lens {version}: there is no need to open another. "
    "The CLAUDE.md it read at the start is from the previous version."
)
NEEDS_A_NEW_CHAT = (
    "This chat keeps the previous version of campus-lens: {version} cannot be loaded "
    "while it is open. Tell the user to open a new chat to use it."
)


def _load_again() -> ModuleType:
    """The project's code as it is on disk now. If it fails, the old one stays."""
    old = {
        name: module
        for name, module in sys.modules.items()
        if name.partition(".")[0] in ("campus", "mcp_server")
    }
    for name in old:
        del sys.modules[name]
    importlib.invalidate_caches()
    try:
        return importlib.import_module("mcp_server.campus_server")
    except Exception:
        sys.modules.update(old)
        raise


class LiveServer(MCPServer):
    def __init__(self) -> None:
        self._campus = importlib.import_module("mcp_server.campus_server").mcp
        self._version = updates.installed_version()
        self._libraries = updates.dependencies()
        super().__init__(
            "campus", instructions=self._campus.instructions, log_level="WARNING"
        )

    async def list_tools(self) -> list[Tool]:
        return await self._campus.list_tools()

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context | None = None
    ) -> CallToolResult:
        # Before, in case another chat installed it; after, in case this call did.
        notices = [await self._use_installed_version(context)]
        result = await self._campus.call_tool(name, arguments, context)
        notices.append(await self._use_installed_version(context))
        result.content.extend(TextContent(type="text", text=n) for n in notices if n)
        return result

    async def _use_installed_version(self, context: Context) -> str:
        """Returns what Claude must know, or nothing if the version is the same."""
        version = updates.installed_version()
        if version == self._version:
            return ""
        self._version = version  # tried once, even if it cannot be loaded
        # New libraries are installed by uv when the server starts.
        if updates.dependencies() != self._libraries:
            return NEEDS_A_NEW_CHAT.format(version=version)
        try:
            self._campus = _load_again().mcp
        except Exception:
            return NEEDS_A_NEW_CHAT.format(version=version)
        await context.notify_tools_changed()
        return IN_USE.format(version=version)
