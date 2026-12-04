"""A tiny MCP server for the tests: `python mcp_test_server.py` (stdio) or `... http <port>`."""
import os
import sys

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

server = MCPServer("test")


@server.tool(annotations=ToolAnnotations(read_only_hint=True))
def add(a: int, b: int) -> str:
    """Add two numbers."""
    return str(a + b)


@server.tool()
def delete_note(title: str) -> str:
    """Delete a note (no hints, so it counts as destructive)."""
    return f"deleted {title}"


@server.tool(annotations=ToolAnnotations(destructive_hint=False))
def make_note(title: str) -> str:
    """Create a note; never destroys anything."""
    return f"made {title}"


@server.tool()
def secret() -> str:
    """Return the SECRET environment variable."""
    return os.environ.get("SECRET", "unset")


@server.tool(annotations=ToolAnnotations(read_only_hint=True))
def explode() -> str:
    """Always fails."""
    raise ValueError("kaboom")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "http":
        server.run("streamable-http", host="127.0.0.1", port=int(sys.argv[2]))
    else:
        server.run()
