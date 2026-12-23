"""Protocol-level tests for compare_transfer_channels through the in-memory MCP client."""

from __future__ import annotations

import asyncio
from typing import Any

from mcp import Client
from mcp_helpers import tool_payload

from fx_comparator_mcp.constants import SHORT_DISCLAIMER
from fx_comparator_mcp.server import build_server

TOOL = "compare_transfer_channels"

BREAKDOWN_KEYS = {
    "fixed_fee",
    "intermediary_fee",
    "percentage_fee",
    "tier_rate_percent",
    "explicit_fees_total",
    "residual_principal",
    "fx_spread_percent",
    "hidden_fx_loss",
    "total_cost",
    "all_in_percentage",
    "effective_rate",
}


async def _call(client: Client, arguments: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    result = await client.call_tool(TOOL, arguments)
    return tool_payload(result), result.is_error


def test_compare_tool_schema_and_annotations() -> None:
    async def scenario() -> Any:
        async with Client(build_server()) as client:
            tools = await client.list_tools()
        return next(tool for tool in tools.tools if tool.name == TOOL)

    tool = asyncio.run(scenario())
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    assert tool.annotations.idempotent_hint is True
    schema = tool.input_schema
    properties = schema["properties"]
    assert set(schema["required"]) == {"amount", "source_currency", "target_currency"}
    for field in ("source_currency", "target_currency", "calc_mode"):
        assert properties[field]["type"] == "string"
        assert "enum" not in properties[field]
    assert properties["calc_mode"]["default"] == "send"
    assert properties["amount"] == {}
    assert "max_delivery_days" in properties
    assert "enum" not in properties["max_delivery_days"]
    assert properties["max_delivery_days"].get("default") is None


def test_compare_protocol_golden_5000_usd_to_jpy_deadline_3() -> None:
    async def scenario() -> dict[str, Any]:
        async with Client(build_server()) as client:
            payload, is_error = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "USD",
                    "target_currency": "JPY",
                    "max_delivery_days": 3,
                },
            )
            assert is_error is False
            return payload

    payload = asyncio.run(scenario())
    assert payload["status"] == "ok"
    assert payload["calc_mode"] == "send"
    assert payload["source_currency"] == "USD"
    assert payload["target_currency"] == "JPY"
    assert payload["amount"] == "5000.00"
    assert payload["amount_currency"] == "USD"
    assert payload["max_delivery_days"] == 3
    assert payload["mid_rate"] == "161.7625023413"

    eligible = payload["eligible"]
    assert [entry["channel_id"] for entry in eligible] == ["wise", "paypal_xoom"]
    assert [entry["rank"] for entry in eligible] == [1, 2]
    assert [entry["net_target"] for entry in eligible] == ["804932", "783765"]
    wise = eligible[0]
    assert wise["channel_name"] == "Wise"
    assert wise["channel_category"] == "delivery"
    assert (wise["delivery_days_min"], wise["delivery_days_max"]) == (1, 2)
    assert wise["amount_source"] == "5000.00"
    assert "requested_target" not in wise
    assert wise["breakdown"] == {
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
    }
    assert set(wise) == {
        "rank",
        "channel_id",
        "channel_name",
        "channel_category",
        "delivery_days_min",
        "delivery_days_max",
        "amount_source",
        "net_target",
        "breakdown",
    }
    assert eligible[1]["channel_id"] == "paypal_xoom"
    assert eligible[1]["net_target"] == "783765"
    assert set(eligible[1]["breakdown"]) == BREAKDOWN_KEYS

    excluded = payload["excluded"]
    assert [entry["channel_id"] for entry in excluded] == ["bank_wire", "credit_card"]
    bank_wire, card = excluded
    assert bank_wire["reason_code"] == "TOO_SLOW"
    assert "5 day(s)" in bank_wire["message"]
    assert "3 day(s)" in bank_wire["message"]
    assert "2 day(s)" in bank_wire["message"]
    assert bank_wire["net_target"] == "795923"
    assert bank_wire["breakdown"]["total_cost"] == "79.68"
    assert card["reason_code"] == "DELIVERY_NOT_APPLICABLE"
    assert card["channel_category"] == "card_non_delivery"
    assert (card["delivery_days_min"], card["delivery_days_max"]) == (0, 0)
    assert "zero-day card charge" in card["message"]
    assert card["net_target"] == "792697"
    assert set(card["breakdown"]) == BREAKDOWN_KEYS
    assert set(bank_wire) == {
        "channel_id",
        "channel_name",
        "channel_category",
        "delivery_days_min",
        "delivery_days_max",
        "amount_source",
        "net_target",
        "breakdown",
        "reason_code",
        "message",
    }

    assert payload["savings"] == "21167"
    assert payload["savings_currency"] == "JPY"
    assert "Best eligible" in payload["savings_note"]
    assert payload["as_of"] == "2026-12-23"
    assert payload["source"]
    assert payload["source_url"].startswith("https://")
    assert payload["demo_data"] is True
    assert payload["fees_simulated"] is True
    assert "simulated" in payload["fees_note"].lower()
    assert payload["disclaimer"] == SHORT_DISCLAIMER


def test_compare_without_deadline_and_with_zero_deadline() -> None:
    async def scenario() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        async with Client(build_server()) as client:
            no_key, is_error = await _call(
                client,
                {"amount": 5000, "source_currency": "USD", "target_currency": "JPY"},
            )
            assert is_error is False
            explicit_null, _ = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "USD",
                    "target_currency": "JPY",
                    "max_delivery_days": None,
                },
            )
            zero, _ = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "USD",
                    "target_currency": "JPY",
                    "max_delivery_days": 0,
                },
            )
        return no_key, explicit_null, zero

    no_key, explicit_null, zero = asyncio.run(scenario())
    assert no_key == explicit_null
    assert no_key["max_delivery_days"] is None
    assert [entry["channel_id"] for entry in no_key["eligible"]] == [
        "wise",
        "bank_wire",
        "paypal_xoom",
    ]
    assert [entry["channel_id"] for entry in no_key["excluded"]] == ["credit_card"]
    assert no_key["excluded"][0]["reason_code"] == "DELIVERY_NOT_APPLICABLE"
    assert no_key["savings"] == "21167"

    assert zero["eligible"] == []
    assert {entry["channel_id"]: entry["reason_code"] for entry in zero["excluded"]} == {
        "bank_wire": "TOO_SLOW",
        "wise": "TOO_SLOW",
        "credit_card": "DELIVERY_NOT_APPLICABLE",
        "paypal_xoom": "TOO_SLOW",
    }
    assert zero["savings"] is None
    assert "No channel is eligible" in zero["savings_note"]


def test_compare_receive_mode_protocol() -> None:
    async def scenario() -> dict[str, Any]:
        async with Client(build_server()) as client:
            payload, is_error = await _call(
                client,
                {
                    "amount": 100000,
                    "source_currency": "USD",
                    "target_currency": "JPY",
                    "max_delivery_days": 3,
                    "calc_mode": "receive",
                },
            )
            assert is_error is False
            return payload

    payload = asyncio.run(scenario())
    assert payload["status"] == "ok"
    assert payload["calc_mode"] == "receive"
    assert payload["amount"] == "100000"
    assert payload["amount_currency"] == "JPY"
    assert payload["mid_rate"] == "161.7625023413"
    assert [entry["channel_id"] for entry in payload["eligible"]] == ["paypal_xoom", "wise"]
    assert [entry["rank"] for entry in payload["eligible"]] == [1, 2]
    for entry in payload["eligible"]:
        assert entry["requested_target"] == "100000"
        assert entry["net_target"] == "100000"
        assert entry["channel_category"] == "delivery"
    paypal, wise = payload["eligible"]
    assert paypal["amount_source"] == "642.30"
    assert paypal["breakdown"] == {
        "fixed_fee": "4.99",
        "intermediary_fee": "0.00",
        "percentage_fee": "0.00",
        "tier_rate_percent": "0.00",
        "explicit_fees_total": "4.99",
        "residual_principal": "637.31",
        "fx_spread_percent": "3.00",
        "hidden_fx_loss": "19.12",
        "total_cost": "24.11",
        "all_in_percentage": "3.753698",
        "effective_rate": "155.69048731",
    }
    assert wise["amount_source"] == "623.73"
    assert {entry["channel_id"]: entry["reason_code"] for entry in payload["excluded"]} == {
        "bank_wire": "TOO_SLOW",
        "credit_card": "DELIVERY_NOT_APPLICABLE",
    }
    assert payload["savings"] == "0"
    assert payload["savings_currency"] == "JPY"


def test_compare_rejects_bad_inputs_with_validation_envelopes() -> None:
    async def scenario() -> dict[str, dict[str, Any]]:
        results: dict[str, dict[str, Any]] = {}
        base = {"amount": 5000, "source_currency": "USD", "target_currency": "JPY"}
        async with Client(build_server()) as client:
            cases = {
                "lowercase_currency": {**base, "source_currency": "usd"},
                "ambiguous_currency": {**base, "target_currency": "¥"},
                "same_currency": {**base, "target_currency": "美元"},
                "negative_amount": {**base, "amount": -1},
                "overprecise_receive": {
                    **base,
                    "amount": 100.5,
                    "calc_mode": "receive",
                },
                "bad_delivery_days": {**base, "max_delivery_days": -1},
                "text_delivery_days": {**base, "max_delivery_days": "abc"},
                "bool_delivery_days": {**base, "max_delivery_days": True},
                "float_delivery_days": {**base, "max_delivery_days": 2.5},
                "bad_calc_mode": {**base, "calc_mode": "instant"},
            }
            for name, arguments in cases.items():
                payload, is_error = await _call(client, arguments)
                assert is_error is False, name
                results[name] = payload
            # Deterministic correction paths: numeric-string delivery days and lowercase currency.
            string_days, _ = await _call(client, {**base, "max_delivery_days": "3"})
            results["string_delivery_days"] = string_days
        return results

    results = asyncio.run(scenario())
    assert results["lowercase_currency"]["error_code"] == "INVALID_CURRENCY"
    assert results["lowercase_currency"]["retry_instruction"]["corrected_call"] == {
        "tool": TOOL,
        "arguments": {
            "amount": 5000,
            "source_currency": "USD",
            "target_currency": "JPY",
            "max_delivery_days": None,
            "calc_mode": "send",
        },
    }
    assert results["ambiguous_currency"]["error_code"] == "AMBIGUOUS_CURRENCY"
    assert [
        entry["arguments"]["target_currency"]
        for entry in results["ambiguous_currency"]["retry_instruction"]["alternative_calls"]
    ] == ["JPY", "CNY"]
    assert all(
        call["tool"] == TOOL
        for call in results["ambiguous_currency"]["retry_instruction"]["alternative_calls"]
    )
    assert results["same_currency"]["error_code"] == "SAME_CURRENCY"
    assert results["negative_amount"]["error_code"] == "INVALID_AMOUNT"
    assert results["overprecise_receive"]["error_code"] == "INVALID_AMOUNT"
    assert "JPY has 0 decimal place" in results["overprecise_receive"]["message"]
    for key in ("bad_delivery_days", "text_delivery_days", "bool_delivery_days", "float_delivery_days"):
        assert results[key]["error_code"] == "INVALID_DELIVERY_DAYS", key
        assert results[key]["field"] == "max_delivery_days", key
        assert results[key]["retry_instruction"]["action"] == "ask_user", key
    assert results["bad_calc_mode"]["error_code"] == "INVALID_CALC_MODE"
    assert all(
        call["tool"] == TOOL
        for call in results["bad_calc_mode"]["retry_instruction"]["alternative_calls"]
    )

    string_days = results["string_delivery_days"]
    assert string_days["status"] == "validation_error"
    assert string_days["error_code"] == "INVALID_DELIVERY_DAYS"
    retry = string_days["retry_instruction"]
    assert retry["action"] == "retry"
    assert retry["corrected_call"]["tool"] == TOOL
    assert retry["corrected_call"]["arguments"]["max_delivery_days"] == 3


def test_compare_self_heal_retry_and_determinism() -> None:
    async def scenario() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        async with Client(build_server()) as client:
            bad, _ = await _call(
                client,
                {
                    "amount": "5000",
                    "source_currency": "usd",
                    "target_currency": "JPY",
                    "max_delivery_days": "3",
                },
            )
            first_fix = bad["retry_instruction"]["corrected_call"]["arguments"]
            still_bad, _ = await _call(client, first_fix)
            second_fix = still_bad["retry_instruction"]["corrected_call"]["arguments"]
            healed, is_error = await _call(client, second_fix)
            assert is_error is False
            repeat, _ = await _call(client, second_fix)
        return bad, still_bad, healed if healed == repeat else {}

    bad, still_bad, healed = asyncio.run(scenario())
    assert bad["error_code"] == "INVALID_CURRENCY"
    assert still_bad["error_code"] == "INVALID_DELIVERY_DAYS"
    assert still_bad["retry_instruction"]["action"] == "retry"
    assert healed["status"] == "ok"
    assert healed["max_delivery_days"] == 3
    assert [entry["channel_id"] for entry in healed["eligible"]] == ["wise", "paypal_xoom"]
    assert healed["savings"] == "21167"
