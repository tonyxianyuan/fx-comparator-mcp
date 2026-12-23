"""Protocol-level tests for the channels resource and calculate_channel_detail (send mode)."""

from __future__ import annotations

import asyncio

from mcp import Client
from mcp_helpers import call_tool, read_resource_json, tool_payload

from fx_comparator_mcp.constants import SHORT_DISCLAIMER
from fx_comparator_mcp.server import build_server


def test_channels_resource_lists_all_four_channels() -> None:
    async def scenario() -> dict[str, object]:
        return await read_resource_json(build_server(), "fx://channels")

    payload = asyncio.run(scenario())
    assert payload["status"] == "ok"
    assert payload["demo_data"] is True
    assert payload["fees_simulated"] is True
    assert payload["fee_order"] == [
        "fixed_fee",
        "intermediary_fee",
        "tiered_percentage_fee",
        "fx_conversion",
    ]
    assert payload["disclaimer"] == SHORT_DISCLAIMER
    channels = {entry["id"]: entry for entry in payload["channels"]}
    assert set(channels) == {"bank_wire", "wise", "credit_card", "paypal_xoom"}
    wise = channels["wise"]
    assert wise["fixed_fee_usd"] == "1.50"
    assert [tier["rate_percent"] for tier in wise["fee_tiers"]] == ["0.65", "0.45", "0.32"]
    assert [tier["up_to_usd"] for tier in wise["fee_tiers"]] == ["1000.00", "10000.00", None]
    assert wise["delivery_days_min"] == 1 and wise["delivery_days_max"] == 2
    assert channels["credit_card"]["category"] == "card_non_delivery"
    assert channels["credit_card"]["delivery_days_max"] == 0
    assert channels["bank_wire"]["delivery_days_max"] == 5
    assert channels["paypal_xoom"]["fx_spread_percent"] == "3.00"
    for entry in channels.values():
        assert entry["source_url"].startswith("https://")
        assert entry["verified_at"] == "2026-12-23"
        assert "simulated" in entry["fee_note"].lower()


def test_list_supported_options_includes_channels() -> None:
    async def scenario() -> dict[str, object]:
        return await call_tool(build_server(), "list_supported_options")

    payload = asyncio.run(scenario())
    assert payload["status"] == "ok"
    channel_ids = [entry["id"] for entry in payload["channels"]]
    assert channel_ids == ["bank_wire", "wise", "credit_card", "paypal_xoom"]
    for entry in payload["channels"]:
        assert entry["display_name"]
        assert entry["category"] in {"delivery", "card_non_delivery"}
        assert "delivery_days_max" in entry


def test_detail_tool_schema_parameters_and_annotations() -> None:
    async def scenario() -> list[object]:
        server = build_server()
        async with Client(server) as client:
            tools = await client.list_tools()
        return [tool for tool in tools.tools if tool.name == "calculate_channel_detail"]

    tools = asyncio.run(scenario())
    assert len(tools) == 1
    tool = tools[0]
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    assert tool.annotations.idempotent_hint is True
    schema = tool.input_schema
    assert set(schema["required"]) == {
        "amount",
        "source_currency",
        "target_currency",
        "channel_id",
    }
    assert "calc_mode" in schema["properties"]
    assert schema["properties"]["calc_mode"]["default"] == "send"
    assert "amount" in schema["properties"]


def test_detail_tool_returns_pinned_success_payload_for_wise() -> None:
    async def scenario() -> dict[str, object]:
        return await call_tool(
            build_server(),
            "calculate_channel_detail",
            {
                "amount": 5000,
                "source_currency": "USD",
                "target_currency": "JPY",
                "channel_id": "wise",
            },
        )

    payload = asyncio.run(scenario())
    assert payload == {
        "status": "ok",
        "calc_mode": "send",
        "channel": {"id": "wise", "display_name": "Wise", "category": "delivery"},
        "source_currency": "USD",
        "target_currency": "JPY",
        "amount_source": "5000.00",
        "net_target": "804932",
        "mid_rate": "161.7625023413",
        "breakdown": {
            "fixed_fee": "1.50",
            "intermediary_fee": "0.00",
            "percentage_fee": "22.49",
            "tier_rate_percent": "0.45",
            "explicit_fees_total": "23.99",
            "residual_principal": "4976.01",
            "fx_spread_percent": "0.00",
            "hidden_fx_loss": "0.00",
            "total_cost": "23.99",
            "all_in_percentage": "0.479800",
            "effective_rate": "160.98640000",
        },
        "as_of": "2026-12-23",
        "source": payload["source"],
        "source_url": payload["source_url"],
        "demo_data": True,
        "fees_simulated": True,
        "fees_note": payload["fees_note"],
        "disclaimer": SHORT_DISCLAIMER,
    }
    assert payload["source"]
    assert payload["source_url"].startswith("https://")
    assert "simulated" in payload["fees_note"].lower()


def test_detail_tool_works_for_all_four_channels() -> None:
    async def scenario() -> dict[str, dict[str, object]]:
        server = build_server()
        results: dict[str, dict[str, object]] = {}
        async with Client(server) as client:
            for channel_id in ("bank_wire", "wise", "credit_card", "paypal_xoom"):
                result = await client.call_tool(
                    "calculate_channel_detail",
                    {
                        "amount": "5000",
                        "source_currency": "USD",
                        "target_currency": "JPY",
                        "channel_id": channel_id,
                    },
                )
                results[channel_id] = tool_payload(result)
        return results

    results = asyncio.run(scenario())
    assert results["bank_wire"]["net_target"] == "795923"
    assert results["wise"]["net_target"] == "804932"
    assert results["credit_card"]["net_target"] == "792697"
    assert results["paypal_xoom"]["net_target"] == "783765"
    assert results["bank_wire"]["breakdown"]["total_cost"] == "79.68"
    assert results["credit_card"]["breakdown"]["hidden_fx_loss"] == "24.63"
    for payload in results.values():
        assert payload["status"] == "ok"
        assert payload["calc_mode"] == "send"
        assert payload["demo_data"] is True
        assert payload["fees_simulated"] is True
        assert payload["disclaimer"] == SHORT_DISCLAIMER
        assert payload["as_of"] == "2026-12-23"
