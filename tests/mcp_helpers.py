"""Helpers for protocol-level tests through the in-memory MCP client."""

from __future__ import annotations

import json
from typing import Any

from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, ReadResourceResult


async def call_tool(server: MCPServer, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    async with Client(server) as client:
        result: CallToolResult = await client.call_tool(name, arguments or {})
    return tool_payload(result)


def tool_payload(result: CallToolResult) -> dict[str, Any]:
    if result.structured_content is not None:
        payload = result.structured_content
        assert isinstance(payload, dict)
        return payload
    text = result.content[0].text
    parsed = json.loads(text)
    assert isinstance(parsed, dict)
    return parsed


async def read_resource_json(server: MCPServer, uri: str) -> dict[str, Any]:
    async with Client(server) as client:
        result: ReadResourceResult = await client.read_resource(uri)
    content = result.contents[0]
    text = getattr(content, "text", None)
    assert text is not None
    parsed = json.loads(text)
    assert isinstance(parsed, dict)
    return parsed
