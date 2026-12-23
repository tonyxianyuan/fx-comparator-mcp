"""Protocol-level receive-mode tests through the in-memory MCP client."""

from __future__ import annotations

import asyncio

from mcp_helpers import call_tool

from fx_comparator_mcp.constants import SHORT_DISCLAIMER
from fx_comparator_mcp.server import build_server


def test_detail_tool_receive_mode_end_to_end() -> None:
    async def scenario() -> dict[str, object]:
        return await call_tool(
            build_server(),
            "calculate_channel_detail",
            {
                "amount": 100000,
                "source_currency": "USD",
                "target_currency": "JPY",
                "channel_id": "wise",
                "calc_mode": "receive",
            },
        )

    payload = asyncio.run(scenario())
    assert payload["status"] == "ok"
    assert payload["calc_mode"] == "receive"
    assert payload["channel"] == {"id": "wise", "display_name": "Wise", "category": "delivery"}
    assert payload["source_currency"] == "USD"
    assert payload["target_currency"] == "JPY"
    assert payload["amount_source"] == "623.73"
    assert payload["requested_target"] == "100000"
    assert payload["net_target"] == "100000"
    assert payload["mid_rate"] == "161.7625023413"
    assert payload["breakdown"] == {
        "fixed_fee": "1.50",
        "intermediary_fee": "0.00",
        "percentage_fee": "4.04",
        "tier_rate_percent": "0.65",
        "explicit_fees_total": "5.54",
        "residual_principal": "618.19",
        "fx_spread_percent": "0.00",
        "hidden_fx_loss": "0.00",
        "total_cost": "5.54",
        "all_in_percentage": "0.888205",
        "effective_rate": "160.32578199",
    }
    assert payload["as_of"] == "2026-12-23"
    assert payload["source"]
    assert payload["source_url"].startswith("https://")
    assert payload["demo_data"] is True
    assert payload["fees_simulated"] is True
    assert payload["disclaimer"] == SHORT_DISCLAIMER


def test_detail_tool_receive_mode_works_for_all_channels_and_is_deterministic() -> None:
    async def scenario() -> dict[str, dict[str, object]]:
        server = build_server()
        results: dict[str, dict[str, object]] = {}
        for channel_id in ("bank_wire", "wise", "credit_card", "paypal_xoom"):
            arguments = {
                "amount": "1000.00",
                "source_currency": "EUR",
                "target_currency": "USD",
                "channel_id": channel_id,
                "calc_mode": "receive",
            }
            first = await call_tool(server, "calculate_channel_detail", arguments)
            second = await call_tool(server, "calculate_channel_detail", arguments)
            assert first == second
            results[channel_id] = first
        return results

    results = asyncio.run(scenario())
    for channel_id, payload in results.items():
        assert payload["status"] == "ok", channel_id
        assert payload["calc_mode"] == "receive"
        assert payload["requested_target"] == "1000.00"
        assert float(str(payload["net_target"])) >= 1000.0
        assert payload["breakdown"]["total_cost"]
        assert payload["demo_data"] is True


def test_receive_round_trip_through_protocol_matches_send() -> None:
    async def scenario() -> tuple[dict[str, object], dict[str, object]]:
        server = build_server()
        receive_payload = await call_tool(
            server,
            "calculate_channel_detail",
            {
                "amount": 804932,
                "source_currency": "USD",
                "target_currency": "JPY",
                "channel_id": "wise",
                "calc_mode": "receive",
            },
        )
        required = receive_payload["amount_source"]
        send_payload = await call_tool(
            server,
            "calculate_channel_detail",
            {
                "amount": required,
                "source_currency": "USD",
                "target_currency": "JPY",
                "channel_id": "wise",
            },
        )
        return receive_payload, send_payload

    receive_payload, send_payload = asyncio.run(scenario())
    assert receive_payload["amount_source"] == "5000.00"
    assert send_payload["calc_mode"] == "send"
    assert receive_payload["net_target"] == send_payload["net_target"] == "804932"
    assert receive_payload["breakdown"] == send_payload["breakdown"]
