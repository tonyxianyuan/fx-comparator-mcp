"""MCP server surface: resources and tools, and nothing else.

The transport is stdio. All computation happens in pure modules; this module only loads
validated datasets, adapts payloads to JSON and registers MCP resources and tools.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from fx_comparator_mcp.constants import SERVER_INSTRUCTIONS, SERVER_NAME, SERVER_VERSION
from fx_comparator_mcp.datasets import get_currencies, get_mid_market_rates
from fx_comparator_mcp.payloads import (
    currencies_payload,
    mid_market_rates_payload,
    supported_options_payload,
)

_READ_ONLY_TOOL = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

UNSUPPORTED_NOTE = (
    "Only the six listed currencies are supported; this server never fetches live rates."
)


def _json_text(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def build_server() -> MCPServer:
    """Create a fresh server bound to the packaged, validated datasets."""

    currencies = get_currencies()
    rates = get_mid_market_rates()

    server = MCPServer(
        name=SERVER_NAME,
        version=SERVER_VERSION,
        instructions=SERVER_INSTRUCTIONS,
    )

    @server.resource(
        "fx://currencies",
        name="currencies",
        title="Supported currencies",
        description=(
            "Currency metadata: ISO code, Chinese name, unambiguous symbols, minor unit, "
            "aliases and the explicit ambiguous-symbol table."
        ),
        mime_type="application/json",
    )
    def currencies_resource() -> str:
        return _json_text(currencies_payload(currencies))

    @server.resource(
        "fx://rates/mid-market",
        name="mid-market-rates",
        title="Dated mid-market reference rates",
        description=(
            "Mid-market reference rates anchored to USD as decimal strings, with the rate "
            "date, source, source URL and verification metadata."
        ),
        mime_type="application/json",
    )
    def mid_market_rates_resource() -> str:
        return _json_text(mid_market_rates_payload(rates))

    @server.tool(
        name="list_supported_options",
        title="List supported options",
        description=(
            "List the six supported currencies with Chinese names, symbols, minor units and "
            "aliases, the ambiguous-symbol table, and the mid-market rate date and provenance. "
            "Use this when a request is ambiguous so the user can choose instead of guessing."
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def list_supported_options() -> dict[str, Any]:
        return supported_options_payload(currencies, rates)

    return server


# Module-level instance for `mcp run` / `mcp dev` and Inspector tooling.
mcp = build_server()


def main() -> None:
    """Console entry point: run the MCP server over stdio."""

    mcp.run()
