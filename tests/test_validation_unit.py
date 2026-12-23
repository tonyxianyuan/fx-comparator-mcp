"""Unit tests for every branch of the self-healing validation module."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest

from fx_comparator_mcp.datasets import get_channels, get_currencies
from fx_comparator_mcp.validation import (
    MAX_AMOUNT,
    MAX_DELIVERY_DAYS,
    ErrorCode,
    ToolValidationError,
    ValidationIssue,
    resolve_amount,
    resolve_calc_mode,
    resolve_channel,
    resolve_currency,
    resolve_delivery_days,
    resolve_same_currency,
)

CURRENCIES = get_currencies()
CHANNELS = get_channels()
TOOL = "calculate_channel_detail"
BASE_ARGS: dict[str, Any] = {
    "amount": 100,
    "source_currency": "USD",
    "target_currency": "JPY",
    "channel_id": "wise",
    "calc_mode": "send",
}


def _issue(call: Callable[[], Any]) -> ValidationIssue:
    with pytest.raises(ToolValidationError) as excinfo:
        call()
    return excinfo.value.issue


def _currency_issue(raw: Any, field: str = "source_currency") -> ValidationIssue:
    return _issue(
        lambda: resolve_currency(
            raw, field, CURRENCIES, tool_name=TOOL, arguments=dict(BASE_ARGS)
        )
    )


def _amount_issue(raw: Any, code: str = "USD") -> ValidationIssue:
    currency = CURRENCIES.currency(code)
    return _issue(
        lambda: resolve_amount(
            raw, "amount", currency, tool_name=TOOL, arguments=dict(BASE_ARGS)
        )
    )


def test_error_code_enum_is_closed_and_documented() -> None:
    assert [code.value for code in ErrorCode] == [
        "INVALID_CURRENCY",
        "AMBIGUOUS_CURRENCY",
        "INVALID_CHANNEL",
        "INVALID_AMOUNT",
        "SAME_CURRENCY",
        "INVALID_CALC_MODE",
        "INVALID_DELIVERY_DAYS",
    ]


def test_every_error_code_has_at_least_one_trigger() -> None:
    triggers: dict[ErrorCode, Callable[[], ValidationIssue]] = {
        ErrorCode.INVALID_CURRENCY: lambda: _currency_issue("XYZ"),
        ErrorCode.AMBIGUOUS_CURRENCY: lambda: _currency_issue("¥"),
        ErrorCode.INVALID_CHANNEL: lambda: _issue(
            lambda: resolve_channel(
                "alipay", "channel_id", CHANNELS, tool_name=TOOL, arguments=dict(BASE_ARGS)
            )
        ),
        ErrorCode.INVALID_AMOUNT: lambda: _amount_issue("-1"),
        ErrorCode.SAME_CURRENCY: lambda: _issue(
            lambda: resolve_same_currency(
                "USD", "USD", "USD", CURRENCIES, tool_name=TOOL, arguments=dict(BASE_ARGS)
            )
        ),
        ErrorCode.INVALID_CALC_MODE: lambda: _issue(
            lambda: resolve_calc_mode(
                "instant", "calc_mode", tool_name=TOOL, arguments=dict(BASE_ARGS)
            )
        ),
        ErrorCode.INVALID_DELIVERY_DAYS: lambda: _issue(
            lambda: resolve_delivery_days(
                -1, "max_delivery_days", tool_name=TOOL, arguments=dict(BASE_ARGS)
            )
        ),
    }
    assert set(triggers) == set(ErrorCode)
    for code, trigger in triggers.items():
        issue = trigger()
        assert issue.error_code is code
        envelope = issue.to_envelope()
        assert envelope["status"] == "validation_error"
        assert envelope["error_code"] == code.value
        assert {"field", "received", "message", "valid_options", "retry_instruction"} <= set(
            envelope
        )
        retry = envelope["retry_instruction"]
        assert {"action", "message", "corrected_call", "alternative_calls", "clarification_question"} <= set(
            retry
        )
        assert "validation_error" in retry["message"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("USD", "USD"),
        ("JPY", "JPY"),
        ("CNY", "CNY"),
        ("EUR", "EUR"),
        ("GBP", "GBP"),
        ("HKD", "HKD"),
        ("美元", "USD"),
        ("美金", "USD"),
        ("US dollar", "USD"),
        ("US$", "USD"),
        ("日元", "JPY"),
        ("日圆", "JPY"),
        ("JP¥", "JPY"),
        ("円", "JPY"),
        ("人民币", "CNY"),
        ("RMB", "CNY"),
        ("CN-yen", "CNY"),
        ("CN¥", "CNY"),
        ("元", "CNY"),
        ("欧元", "EUR"),
        ("euro", "EUR"),
        ("€", "EUR"),
        ("英镑", "GBP"),
        ("British pound", "GBP"),
        ("£", "GBP"),
        ("港币", "HKD"),
        ("港元", "HKD"),
        ("HK$", "HKD"),
        ("HKD", "HKD"),
    ],
)
def test_currency_codes_chinese_names_aliases_and_unambiguous_symbols_map(
    raw: str, expected: str
) -> None:
    resolved = resolve_currency(
        raw, "source_currency", CURRENCIES, tool_name=TOOL, arguments=dict(BASE_ARGS)
    )
    assert resolved == expected


@pytest.mark.parametrize(
    ("symbol", "candidates"),
    [
        ("¥", ["JPY", "CNY"]),
        ("￥", ["JPY", "CNY"]),
        ("$", ["USD", "HKD"]),
    ],
)
def test_ambiguous_symbols_are_never_guessed(symbol: str, candidates: list[str]) -> None:
    issue = _currency_issue(symbol)
    assert issue.error_code is ErrorCode.AMBIGUOUS_CURRENCY
    assert issue.received == symbol
    assert [option["code"] for option in issue.valid_options] == candidates
    retry = issue.retry_instruction
    assert retry["action"] == "ask_user"
    assert retry["corrected_call"] is None
    assert [call["arguments"]["source_currency"] for call in retry["alternative_calls"]] == candidates
    for call in retry["alternative_calls"]:
        assert call["tool"] == TOOL
    assert "never guessed" in issue.message
    assert retry["clarification_question"]


def test_lowercase_currency_code_gets_deterministic_corrected_call() -> None:
    issue = _currency_issue("usd")
    assert issue.error_code is ErrorCode.INVALID_CURRENCY
    assert issue.field == "source_currency"
    assert issue.received == "usd"
    retry = issue.retry_instruction
    assert retry["action"] == "retry"
    assert retry["corrected_call"] == {
        "tool": TOOL,
        "arguments": {
            "amount": 100,
            "source_currency": "USD",
            "target_currency": "JPY",
            "channel_id": "wise",
            "calc_mode": "send",
        },
    }
    assert retry["alternative_calls"] == []
    options = issue.valid_options
    assert {option["code"] for option in options} == {"USD", "JPY", "CNY", "EUR", "GBP", "HKD"}
    assert all(option["chinese_name"] and option["aliases"] and option["symbols"] for option in options)


@pytest.mark.parametrize("raw", ["新台币", "ABC", "", "US D", 123, None])
def test_unknown_currency_returns_full_options_and_alternatives(raw: Any) -> None:
    issue = _currency_issue(raw)
    assert issue.error_code is ErrorCode.INVALID_CURRENCY
    assert issue.received == raw
    assert {option["code"] for option in issue.valid_options} == {
        "USD",
        "JPY",
        "CNY",
        "EUR",
        "GBP",
        "HKD",
    }
    retry = issue.retry_instruction
    assert retry["action"] == "ask_user"
    assert retry["corrected_call"] is None
    assert len(retry["alternative_calls"]) == 6
    assert retry["clarification_question"]


def test_channel_validation_accepts_known_ids_and_repairs_case() -> None:
    for channel_id in ("bank_wire", "wise", "credit_card", "paypal_xoom"):
        assert (
            resolve_channel(
                channel_id, "channel_id", CHANNELS, tool_name=TOOL, arguments=dict(BASE_ARGS)
            )
            == channel_id
        )
    issue = _issue(
        lambda: resolve_channel(
            "WISE", "channel_id", CHANNELS, tool_name=TOOL, arguments=dict(BASE_ARGS)
        )
    )
    assert issue.error_code is ErrorCode.INVALID_CHANNEL
    assert issue.retry_instruction["action"] == "retry"
    assert issue.retry_instruction["corrected_call"]["arguments"]["channel_id"] == "wise"


@pytest.mark.parametrize("raw", ["alipay", "bank", "", 123, None])
def test_unknown_channel_lists_all_supported_channels(raw: Any) -> None:
    issue = _issue(
        lambda: resolve_channel(
            raw, "channel_id", CHANNELS, tool_name=TOOL, arguments=dict(BASE_ARGS)
        )
    )
    assert issue.error_code is ErrorCode.INVALID_CHANNEL
    assert [option["id"] for option in issue.valid_options] == [
        "bank_wire",
        "wise",
        "credit_card",
        "paypal_xoom",
    ]
    assert issue.retry_instruction["action"] == "ask_user"
    assert len(issue.retry_instruction["alternative_calls"]) == 4


@pytest.mark.parametrize(
    ("raw", "code", "expected"),
    [
        (5000, "USD", "5000.00"),
        (1234.56, "USD", "1234.56"),
        ("5000", "USD", "5000.00"),
        (" 100.5 ", "USD", "100.50"),
        ("+100", "USD", "100.00"),
        ("100", "JPY", "100"),
        (Decimal("42.10"), "EUR", "42.10"),
        (MAX_AMOUNT, "USD", "1000000000.00"),
    ],
)
def test_amount_accepts_numbers_and_decimal_strings(raw: Any, code: str, expected: str) -> None:
    value = resolve_amount(
        raw,
        "amount",
        CURRENCIES.currency(code),
        tool_name=TOOL,
        arguments=dict(BASE_ARGS),
    )
    assert value == Decimal(expected)
    assert isinstance(value, Decimal)


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (True, "USD"),
        (False, "USD"),
        (None, "USD"),
        ([100], "USD"),
        ({"value": 100}, "USD"),
        ("-100", "USD"),
        (-1, "USD"),
        (0, "USD"),
        ("0", "USD"),
        ("0.00", "USD"),
        ("NaN", "USD"),
        ("nan", "USD"),
        ("Infinity", "USD"),
        ("-Infinity", "USD"),
        (float("nan"), "USD"),
        (float("inf"), "USD"),
        ("abc", "USD"),
        ("", "USD"),
        ("12,000", "USD"),
        ("$100", "USD"),
        ("1e3", "USD"),
        ("12.3.4", "USD"),
        ("100.5", "JPY"),
        ("100.50", "JPY"),
        ("10.001", "USD"),
        ("100.500", "USD"),
        ("1000000000.01", "USD"),
        (1000000001, "USD"),
    ],
)
def test_amount_rejects_invalid_values_without_raising(raw: Any, code: str) -> None:
    issue = _amount_issue(raw, code)
    assert issue.error_code is ErrorCode.INVALID_AMOUNT
    assert issue.field == "amount"
    assert issue.received is raw or issue.received == raw
    assert issue.valid_options == []
    assert issue.retry_instruction["action"] == "ask_user"
    assert issue.retry_instruction["corrected_call"] is None
    assert issue.retry_instruction["clarification_question"]
    assert "validation_error" in issue.retry_instruction["message"]


def test_over_precise_jpy_message_mentions_decimal_places() -> None:
    issue = _amount_issue("100.5", "JPY")
    assert "JPY has 0 decimal place" in issue.message
    assert "100.5" in issue.message


def test_same_currency_returns_alternatives_excluding_source() -> None:
    issue = _issue(
        lambda: resolve_same_currency(
            "USD", "USD", "美元", CURRENCIES, tool_name=TOOL, arguments=dict(BASE_ARGS)
        )
    )
    assert issue.error_code is ErrorCode.SAME_CURRENCY
    assert issue.field == "target_currency"
    assert issue.received == "美元"
    codes = [option["code"] for option in issue.valid_options]
    assert "USD" not in codes
    assert set(codes) == {"JPY", "CNY", "EUR", "GBP", "HKD"}
    retry = issue.retry_instruction
    assert retry["action"] == "ask_user"
    assert [call["arguments"]["target_currency"] for call in retry["alternative_calls"]] == codes
    assert "USD" in issue.message


def test_same_currency_check_passes_for_distinct_codes() -> None:
    resolve_same_currency(
        "USD", "JPY", "JPY", CURRENCIES, tool_name=TOOL, arguments=dict(BASE_ARGS)
    )


def test_calc_mode_validation_and_case_repair() -> None:
    assert resolve_calc_mode(
        "send", "calc_mode", tool_name=TOOL, arguments=dict(BASE_ARGS)
    ) == "send"
    assert resolve_calc_mode(
        "receive", "calc_mode", tool_name=TOOL, arguments=dict(BASE_ARGS)
    ) == "receive"

    issue = _issue(
        lambda: resolve_calc_mode(
            "SEND", "calc_mode", tool_name=TOOL, arguments=dict(BASE_ARGS)
        )
    )
    assert issue.error_code is ErrorCode.INVALID_CALC_MODE
    assert issue.retry_instruction["action"] == "retry"
    assert issue.retry_instruction["corrected_call"]["arguments"]["calc_mode"] == "send"

    bad = _issue(
        lambda: resolve_calc_mode(
            "instant", "calc_mode", tool_name=TOOL, arguments=dict(BASE_ARGS)
        )
    )
    assert bad.error_code is ErrorCode.INVALID_CALC_MODE
    assert bad.valid_options == ["send", "receive"]
    assert bad.retry_instruction["action"] == "ask_user"
    assert len(bad.retry_instruction["alternative_calls"]) == 2


@pytest.mark.parametrize("raw", [None, 0, 1, 3, 5, 365, 3.0, float(0)])
def test_delivery_days_accepts_valid_integer_values(raw: Any) -> None:
    result = resolve_delivery_days(
        raw, "max_delivery_days", tool_name=TOOL, arguments=dict(BASE_ARGS)
    )
    assert result is None if raw is None else result == int(raw)


def test_delivery_days_numeric_string_is_deterministically_corrected() -> None:
    issue = _issue(
        lambda: resolve_delivery_days(
            "3", "max_delivery_days", tool_name=TOOL, arguments=dict(BASE_ARGS)
        )
    )
    assert issue.error_code is ErrorCode.INVALID_DELIVERY_DAYS
    assert issue.retry_instruction["action"] == "retry"
    assert issue.retry_instruction["corrected_call"]["arguments"]["max_delivery_days"] == 3


@pytest.mark.parametrize("raw", [-1, 366, 3.5, True, "three", "abc", "-1", [3], {"days": 3}])
def test_delivery_days_rejects_invalid_values(raw: Any) -> None:
    issue = _issue(
        lambda: resolve_delivery_days(
            raw, "max_delivery_days", tool_name=TOOL, arguments=dict(BASE_ARGS)
        )
    )
    assert issue.error_code is ErrorCode.INVALID_DELIVERY_DAYS
    assert issue.valid_options == []
    assert issue.retry_instruction["action"] == "ask_user"
    assert str(MAX_DELIVERY_DAYS) in issue.message
