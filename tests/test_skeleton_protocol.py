"""Protocol-level tests for the walking-skeleton MCP surface (in-memory client)."""

from __future__ import annotations

import asyncio
import json

from mcp import Client
from mcp_helpers import read_resource_json, tool_payload

from fx_comparator_mcp.constants import SHORT_DISCLAIMER
from fx_comparator_mcp.models import CURRENCY_CODES
from fx_comparator_mcp.server import build_server


def test_server_lists_resources_and_tools() -> None:
    async def scenario() -> None:
        server = build_server()
        async with Client(server) as client:
            resources = await client.list_resources()
            tools = await client.list_tools()

        uris = {str(resource.uri) for resource in resources.resources}
        assert {"fx://currencies", "fx://rates/mid-market"} <= uris
        tool_names = {tool.name for tool in tools.tools}
        assert "list_supported_options" in tool_names
        option_tool = next(tool for tool in tools.tools if tool.name == "list_supported_options")
        assert option_tool.annotations is not None
        assert option_tool.annotations.read_only_hint is True
        assert option_tool.annotations.idempotent_hint is True

    asyncio.run(scenario())


def test_currencies_resource_returns_six_currencies_with_metadata() -> None:
    async def scenario() -> dict[str, object]:
        return await read_resource_json(build_server(), "fx://currencies")

    payload = asyncio.run(scenario())
    assert payload["status"] == "ok"
    assert payload["demo_data"] is True
    assert payload["disclaimer"] == SHORT_DISCLAIMER
    assert payload["source"]
    assert payload["as_of"] == "2026-12-23"
    assert {entry["code"] for entry in payload["currencies"]} == set(CURRENCY_CODES)
    usd = next(entry for entry in payload["currencies"] if entry["code"] == "USD")
    assert usd["chinese_name"] == "美元"
    assert usd["minor_unit"] == "2"
    assert "US$" in usd["symbols"]
    assert "美金" in usd["aliases"]
    jpy = next(entry for entry in payload["currencies"] if entry["code"] == "JPY")
    assert jpy["minor_unit"] == "0"
    ambiguous = {entry["symbol"]: entry["candidate_codes"] for entry in payload["ambiguous_symbols"]}
    assert set(ambiguous["¥"]) == {"JPY", "CNY"}
    assert set(ambiguous["$"]) == {"USD", "HKD"}


def test_mid_market_resource_returns_dated_rates() -> None:
    async def scenario() -> dict[str, object]:
        return await read_resource_json(build_server(), "fx://rates/mid-market")

    payload = asyncio.run(scenario())
    assert payload["status"] == "ok"
    assert payload["base_currency"] == "USD"
    assert payload["as_of"] == "2026-12-23"
    assert payload["demo_data"] is True
    assert payload["disclaimer"] == SHORT_DISCLAIMER
    assert payload["source"]
    assert payload["source_url"].startswith("https://")
    assert set(payload["rates"]) == set(CURRENCY_CODES)
    assert payload["rates"] == {
        "USD": "1",
        "JPY": "161.7625023413",
        "CNY": "6.7030342761",
        "EUR": "0.9365049635",
        "GBP": "0.7835737029",
        "HKD": "7.8371417869",
    }
    for rate in payload["rates"].values():
        assert isinstance(rate, str)


def test_list_supported_options_tool_returns_currencies_and_provenance() -> None:
    async def scenario() -> None:
        server = build_server()
        async with Client(server) as client:
            result = await client.call_tool("list_supported_options", {})
        return result

    result = asyncio.run(scenario())
    assert result.is_error is False
    payload = tool_payload(result)
    assert payload["status"] == "ok"
    assert payload["demo_data"] is True
    assert payload["disclaimer"] == SHORT_DISCLAIMER
    assert payload["as_of"] == "2026-12-23"
    assert payload["source"]
    assert {entry["code"] for entry in payload["currencies"]} == set(CURRENCY_CODES)
    # Tool result is pure JSON: it must round-trip without any Decimal leaking out.
    assert json.loads(json.dumps(payload)) == payload
