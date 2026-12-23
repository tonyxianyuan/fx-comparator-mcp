"""Protocol-level self-healing validation tests through the in-memory MCP client."""

from __future__ import annotations

import asyncio
from typing import Any

from mcp import Client
from mcp_helpers import tool_payload

from fx_comparator_mcp.server import build_server

TOOL = "calculate_channel_detail"


def _base_arguments() -> dict[str, Any]:
    return {
        "amount": 5000,
        "source_currency": "USD",
        "target_currency": "JPY",
        "channel_id": "wise",
    }


async def _call(client: Client, arguments: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    result = await client.call_tool(TOOL, arguments)
    return tool_payload(result), result.is_error


def test_tool_schema_is_permissive_strings_for_currencies_and_channels() -> None:
    async def scenario() -> tuple[dict[str, Any], dict[str, Any]]:
        async with Client(build_server()) as client:
            tools = await client.list_tools()
        tool = next(tool for tool in tools.tools if tool.name == TOOL)
        return tool.input_schema, tool.output_schema or {}

    schema, _ = asyncio.run(scenario())
    properties = schema["properties"]
    for field in ("source_currency", "target_currency", "channel_id", "calc_mode"):
        assert properties[field]["type"] == "string"
        assert "enum" not in properties[field]
        assert "const" not in properties[field]
    assert properties["calc_mode"]["default"] == "send"
    # amount is deliberately unconstrained at the schema level so bool/null/list reach the validator
    assert properties["amount"] == {}
    assert set(schema["required"]) == {
        "amount",
        "source_currency",
        "target_currency",
        "channel_id",
    }


def test_chinese_currency_names_and_unambiguous_aliases_succeed() -> None:
    cases = [
        ("美金", "日元"),
        ("美元", "日元"),
        ("美元", "港币"),
        ("人民币", "美元"),
        ("欧元", "US$"),
        ("英镑", "HK$"),
        ("RMB", "HK$"),
        ("CN-yen", "US$"),
        ("USD", "円"),
    ]

    async def scenario() -> dict[tuple[str, str], dict[str, Any]]:
        results: dict[tuple[str, str], dict[str, Any]] = {}
        async with Client(build_server()) as client:
            for source, target in cases:
                payload, is_error = await _call(
                    client,
                    {
                        "amount": 5000,
                        "source_currency": source,
                        "target_currency": target,
                        "channel_id": "wise",
                    },
                )
                assert is_error is False
                results[(source, target)] = payload
        return results

    results = asyncio.run(scenario())
    for payload in results.values():
        assert payload["status"] == "ok"
        assert payload["calc_mode"] == "send"
        assert payload["amount_source"] == "5000.00"
    assert results[("美金", "日元")] == results[("美元", "日元")]
    assert results[("USD", "円")]["target_currency"] == "JPY"
    assert results[("欧元", "US$")]["source_currency"] == "EUR"
    assert results[("欧元", "US$")]["target_currency"] == "USD"


def test_lowercase_currency_returns_structured_error_then_corrected_call_succeeds() -> None:
    async def scenario() -> tuple[dict[str, Any], bool, dict[str, Any], dict[str, Any]]:
        async with Client(build_server()) as client:
            arguments = _base_arguments()
            arguments["source_currency"] = "usd"
            error_payload, is_error = await _call(client, arguments)
            corrected = error_payload["retry_instruction"]["corrected_call"]["arguments"]
            healed, healed_error = await _call(client, corrected)
            canonical, _ = await _call(client, _base_arguments())
        return error_payload, is_error, healed, canonical

    error_payload, is_error, healed, canonical = asyncio.run(scenario())
    assert is_error is False
    assert error_payload["status"] == "validation_error"
    assert error_payload["error_code"] == "INVALID_CURRENCY"
    assert error_payload["field"] == "source_currency"
    assert error_payload["received"] == "usd"
    assert error_payload["message"]
    assert "USD" in error_payload["message"]
    options = error_payload["valid_options"]
    assert {option["code"] for option in options} == {"USD", "JPY", "CNY", "EUR", "GBP", "HKD"}
    assert all("chinese_name" in option and "aliases" in option for option in options)
    retry = error_payload["retry_instruction"]
    assert retry["action"] == "retry"
    assert retry["message"]
    assert "validation_error" in retry["message"]
    assert retry["corrected_call"] == {
        "tool": TOOL,
        "arguments": {
            "amount": 5000,
            "source_currency": "USD",
            "target_currency": "JPY",
            "channel_id": "wise",
            "calc_mode": "send",
        },
    }
    assert healed["status"] == "ok"
    assert healed == canonical


def test_ambiguous_symbols_are_never_guessed_and_all_candidates_are_callable() -> None:
    async def scenario() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        async with Client(build_server()) as client:
            yen_error, yen_is_error = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "USD",
                    "target_currency": "¥",
                    "channel_id": "wise",
                },
            )
            dollar_error, _ = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "$",
                    "target_currency": "JPY",
                    "channel_id": "wise",
                },
            )
            candidate_results = []
            for alternative in yen_error["retry_instruction"]["alternative_calls"]:
                payload, is_error = await _call(client, alternative["arguments"])
                assert is_error is False
                candidate_results.append(payload)
            dollar_results = []
            for alternative in dollar_error["retry_instruction"]["alternative_calls"]:
                payload, is_error = await _call(client, alternative["arguments"])
                assert is_error is False
                dollar_results.append(payload)
        return yen_error, dollar_error, candidate_results, dollar_results

    yen_error, dollar_error, candidate_results, dollar_results = asyncio.run(scenario())
    assert yen_error["status"] == "validation_error"
    assert yen_error["error_code"] == "AMBIGUOUS_CURRENCY"
    assert yen_error["field"] == "target_currency"
    assert yen_error["received"] == "¥"
    assert [option["code"] for option in yen_error["valid_options"]] == ["JPY", "CNY"]
    assert [option["chinese_name"] for option in yen_error["valid_options"]] == ["日元", "人民币"]
    yen_retry = yen_error["retry_instruction"]
    assert yen_retry["action"] == "ask_user"
    assert yen_retry["corrected_call"] is None
    assert len(yen_retry["alternative_calls"]) == 2
    assert [call["arguments"]["target_currency"] for call in yen_retry["alternative_calls"]] == [
        "JPY",
        "CNY",
    ]
    assert "never guessed" in yen_error["message"]
    assert yen_retry["clarification_question"]
    assert [payload["target_currency"] for payload in candidate_results] == ["JPY", "CNY"]
    assert all(payload["status"] == "ok" for payload in candidate_results)

    assert dollar_error["status"] == "validation_error"
    assert dollar_error["error_code"] == "AMBIGUOUS_CURRENCY"
    assert dollar_error["field"] == "source_currency"
    assert dollar_error["received"] == "$"
    assert [option["code"] for option in dollar_error["valid_options"]] == ["USD", "HKD"]
    assert [payload["source_currency"] for payload in dollar_results] == ["USD", "HKD"]
    assert all(payload["status"] == "ok" for payload in dollar_results)


def test_unknown_chinese_currency_name_returns_valid_options_and_alternatives() -> None:
    async def scenario() -> dict[str, Any]:
        async with Client(build_server()) as client:
            payload, is_error = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "新台币",
                    "target_currency": "JPY",
                    "channel_id": "wise",
                },
            )
            assert is_error is False
            return payload

    payload = asyncio.run(scenario())
    assert payload["status"] == "validation_error"
    assert payload["error_code"] == "INVALID_CURRENCY"
    assert payload["field"] == "source_currency"
    assert payload["received"] == "新台币"
    assert {option["code"] for option in payload["valid_options"]} == {
        "USD",
        "JPY",
        "CNY",
        "EUR",
        "GBP",
        "HKD",
    }
    retry = payload["retry_instruction"]
    assert retry["action"] == "ask_user"
    assert len(retry["alternative_calls"]) == 6
    assert retry["clarification_question"]
    assert "validation_error" in retry["message"]


def test_unknown_channel_returns_supported_list_and_alternative_call_succeeds() -> None:
    async def scenario() -> tuple[dict[str, Any], dict[str, Any]]:
        async with Client(build_server()) as client:
            payload, is_error = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "USD",
                    "target_currency": "JPY",
                    "channel_id": "alipay",
                },
            )
            assert is_error is False
            first_alternative = payload["retry_instruction"]["alternative_calls"][0]["arguments"]
            healed, _ = await _call(client, first_alternative)
        return payload, healed

    payload, healed = asyncio.run(scenario())
    assert payload["status"] == "validation_error"
    assert payload["error_code"] == "INVALID_CHANNEL"
    assert payload["field"] == "channel_id"
    assert payload["received"] == "alipay"
    assert [option["id"] for option in payload["valid_options"]] == [
        "bank_wire",
        "wise",
        "credit_card",
        "paypal_xoom",
    ]
    assert all("display_name" in option for option in payload["valid_options"])
    assert "credit_card" in payload["message"]
    retry = payload["retry_instruction"]
    assert retry["action"] == "ask_user"
    assert len(retry["alternative_calls"]) == 4
    assert healed["status"] == "ok"
    assert healed["channel"]["id"] == "bank_wire"


def test_case_mismatched_channel_and_calc_mode_have_deterministic_corrections() -> None:
    async def scenario() -> tuple[dict[str, Any], dict[str, Any]]:
        async with Client(build_server()) as client:
            channel_error, _ = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "USD",
                    "target_currency": "JPY",
                    "channel_id": "WISE",
                },
            )
            channel_healed, _ = await _call(
                client, channel_error["retry_instruction"]["corrected_call"]["arguments"]
            )
            mode_error, _ = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "USD",
                    "target_currency": "JPY",
                    "channel_id": "wise",
                    "calc_mode": "SEND",
                },
            )
            mode_healed, _ = await _call(
                client, mode_error["retry_instruction"]["corrected_call"]["arguments"]
            )
        return channel_healed, mode_healed

    channel_healed, mode_healed = asyncio.run(scenario())
    assert channel_healed["status"] == "ok"
    assert channel_healed["channel"]["id"] == "wise"
    assert mode_healed["status"] == "ok"
    assert mode_healed["calc_mode"] == "send"


def test_invalid_calc_mode_string_returns_structured_error() -> None:
    async def scenario() -> dict[str, Any]:
        async with Client(build_server()) as client:
            payload, is_error = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "USD",
                    "target_currency": "JPY",
                    "channel_id": "wise",
                    "calc_mode": "instant",
                },
            )
            assert is_error is False
            return payload

    payload = asyncio.run(scenario())
    assert payload["status"] == "validation_error"
    assert payload["error_code"] == "INVALID_CALC_MODE"
    assert payload["field"] == "calc_mode"
    assert payload["received"] == "instant"
    assert payload["valid_options"] == ["send", "receive"]
    retry = payload["retry_instruction"]
    assert retry["action"] == "ask_user"
    assert len(retry["alternative_calls"]) == 2
    assert retry["clarification_question"]


def test_invalid_amounts_return_structured_errors_through_mcp() -> None:
    cases: list[tuple[Any, str, str]] = [
        (-100, "USD", "JPY"),
        (0, "USD", "JPY"),
        ("0", "USD", "JPY"),
        ("-0.01", "USD", "JPY"),
        ("NaN", "USD", "JPY"),
        ("Infinity", "USD", "JPY"),
        ("-Infinity", "USD", "JPY"),
        ("abc", "USD", "JPY"),
        ("12,000", "USD", "JPY"),
        ("$100", "USD", "JPY"),
        ("1e3", "USD", "JPY"),
        ("100.5", "JPY", "USD"),
        (100.5, "JPY", "USD"),
        ("10.001", "USD", "JPY"),
        (True, "USD", "JPY"),
        (None, "USD", "JPY"),
        ([100], "USD", "JPY"),
        ({"amount": 100}, "USD", "JPY"),
        (1000000001, "USD", "JPY"),
        (1000000000.01, "USD", "JPY"),
    ]

    async def scenario() -> list[tuple[Any, dict[str, Any], bool]]:
        results = []
        async with Client(build_server()) as client:
            for amount, source, target in cases:
                payload, is_error = await _call(
                    client,
                    {
                        "amount": amount,
                        "source_currency": source,
                        "target_currency": target,
                        "channel_id": "wise",
                    },
                )
                results.append((amount, payload, is_error))
        return results

    results = asyncio.run(scenario())
    for amount, payload, is_error in results:
        assert is_error is False, amount
        assert payload["status"] == "validation_error", amount
        assert payload["error_code"] == "INVALID_AMOUNT", amount
        assert payload["field"] == "amount", amount
        assert payload["received"] == amount, amount
        assert payload["message"], amount
        assert payload["valid_options"] == [], amount
        retry = payload["retry_instruction"]
        assert retry["action"] == "ask_user", amount
        assert retry["corrected_call"] is None, amount
        assert retry["alternative_calls"] == [], amount
        assert retry["clarification_question"], amount
        assert "validation_error" in retry["message"], amount


def test_valid_amount_forms_are_accepted_through_mcp() -> None:
    forms: list[Any] = [5000, 5000.0, "5000", "5000.00", " 5000 ", 5000.5]

    async def scenario() -> list[dict[str, Any]]:
        results = []
        async with Client(build_server()) as client:
            for amount in forms:
                payload, is_error = await _call(
                    client,
                    {
                        "amount": amount,
                        "source_currency": "USD",
                        "target_currency": "JPY",
                        "channel_id": "wise",
                    },
                )
                assert is_error is False
                results.append(payload)
        return results

    results = asyncio.run(scenario())
    assert all(payload["status"] == "ok" for payload in results)
    assert results[0]["net_target"] == "804932"
    assert results[1]["net_target"] == "804932"
    assert results[2]["net_target"] == "804932"
    assert results[3]["net_target"] == "804932"


def test_same_currency_transfer_returns_error_with_alternative_calls() -> None:
    async def scenario() -> tuple[dict[str, Any], dict[str, Any]]:
        async with Client(build_server()) as client:
            payload, is_error = await _call(
                client,
                {
                    "amount": 5000,
                    "source_currency": "USD",
                    "target_currency": "美元",
                    "channel_id": "wise",
                },
            )
            assert is_error is False
            alternative = payload["retry_instruction"]["alternative_calls"][0]["arguments"]
            healed, _ = await _call(client, alternative)
        return payload, healed

    payload, healed = asyncio.run(scenario())
    assert payload["status"] == "validation_error"
    assert payload["error_code"] == "SAME_CURRENCY"
    assert payload["field"] == "target_currency"
    assert payload["received"] == "美元"
    assert "USD" in payload["message"]
    options = [option["code"] for option in payload["valid_options"]]
    assert "USD" not in options
    assert set(options) == {"JPY", "CNY", "EUR", "GBP", "HKD"}
    retry = payload["retry_instruction"]
    assert retry["action"] == "ask_user"
    assert retry["corrected_call"] is None
    assert len(retry["alternative_calls"]) == 5
    assert retry["clarification_question"]
    assert healed["status"] == "ok"
    assert healed["target_currency"] == "JPY"


def test_repeated_failures_switch_from_retry_to_ask_user_guidance() -> None:
    async def scenario() -> list[dict[str, Any]]:
        steps: list[dict[str, Any]] = []
        async with Client(build_server()) as client:
            arguments = {
                "amount": 5000,
                "source_currency": "usd",
                "target_currency": "usd",
                "channel_id": "wise",
            }
            first, _ = await _call(client, arguments)
            steps.append(first)
            second_args = first["retry_instruction"]["corrected_call"]["arguments"]
            second, _ = await _call(client, second_args)
            steps.append(second)
            third_args = second["retry_instruction"]["corrected_call"]["arguments"]
            third, _ = await _call(client, third_args)
            steps.append(third)
        return steps

    first, second, third = asyncio.run(scenario())
    assert first["error_code"] == "INVALID_CURRENCY"
    assert first["retry_instruction"]["action"] == "retry"
    assert first["retry_instruction"]["corrected_call"]["arguments"]["source_currency"] == "USD"
    assert second["error_code"] == "INVALID_CURRENCY"
    assert second["field"] == "target_currency"
    assert second["retry_instruction"]["action"] == "retry"
    assert second["retry_instruction"]["corrected_call"]["arguments"]["target_currency"] == "USD"
    assert third["error_code"] == "SAME_CURRENCY"
    assert third["retry_instruction"]["action"] == "ask_user"
    assert third["retry_instruction"]["corrected_call"] is None
    assert "user" in third["retry_instruction"]["message"].lower()
    assert third["retry_instruction"]["clarification_question"]


def test_structural_schema_errors_are_framework_level_not_business_envelopes() -> None:
    # Recorded probe behavior: missing required args and non-string currency args are
    # rejected by MCPServer's argument validation before the tool function runs.
    async def scenario() -> tuple[str, str]:
        async with Client(build_server(), raise_exceptions=False) as client:
            try:
                missing_raw = await client.call_tool(
                    TOOL, {"amount": 5000, "target_currency": "JPY", "channel_id": "wise"}
                )
                missing = (
                    f"is_error={missing_raw.is_error}:{missing_raw.content[0].text[:80]}"
                    if missing_raw.is_error
                    else "unexpected-success"
                )
            except Exception as exc:  # noqa: BLE001
                missing = f"raised:{type(exc).__name__}"
            result = await client.call_tool(
                TOOL,
                {
                    "amount": 5000,
                    "source_currency": 123,
                    "target_currency": "JPY",
                    "channel_id": "wise",
                },
            )
            non_string = f"is_error={result.is_error}:{result.content[0].text[:60]}"
        return missing, non_string

    missing, non_string = asyncio.run(scenario())
    assert missing != "unexpected-success"
    assert missing.startswith(("is_error=True", "raised:"))
    assert non_string.startswith("is_error=True")
