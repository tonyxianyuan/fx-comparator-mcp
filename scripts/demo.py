"""Deterministic, offline end-to-end demo for fx-comparator-mcp.

Run with:

    uv run python scripts/demo.py

The script plays a scripted stub agent against the real in-memory MCP server and walks
through the two canonical flows:

1. Comparing 5,000 USD -> JPY with a 3-day deadline, then a detail follow-up for Wise.
2. Self-healing a request that uses a Chinese currency alias and an ambiguous symbol,
   followed by a second-failure escalation scenario showing when the agent must stop and
   ask the user.

Every displayed value comes from live tool output and is checked against pinned
expectations; any drift makes the script exit non-zero.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from mcp import Client
from mcp.shared.exceptions import MCPError

from fx_comparator_mcp.server import build_server

COMPARE_TOOL = "compare_transfer_channels"
DETAIL_TOOL = "calculate_channel_detail"

EXPECTED_SAVINGS = "21167"
EXPECTED_WISE_NET = "804932"
EXPECTED_PAYPAL_NET = "783765"
EXPECTED_BANK_WIRE_NET = "795923"
EXPECTED_CARD_NET = "792697"
EXPECTED_MID_RATE = "161.7625023413"
EXPECTED_WISE_BREAKDOWN = {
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


class StubAgent:
    """A tiny scripted MCP client with an explicit retry-once-then-escalate policy."""

    def __init__(self, client: Client) -> None:
        self.client = client
        self.transcript: list[str] = []

    def say(self, line: str) -> None:
        self.transcript.append(line)
        print(line)

    async def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        rendered = json.dumps(arguments, ensure_ascii=False)
        self.say(f"AGENT -> {tool} {rendered}")
        try:
            result = await self.client.call_tool(tool, arguments)
        except MCPError as exc:  # pragma: no cover - defensive; business errors are envelopes
            raise AssertionError(f"unexpected protocol error from {tool}: {exc}") from exc
        assert result.is_error is False, f"tool returned a protocol-level error: {result}"
        payload = _tool_payload(result)
        self.say(
            f"TOOL <- status={payload.get('status')} "
            + (
                f"calc_mode={payload.get('calc_mode')}"
                if payload.get("status") == "ok"
                else f"error_code={payload.get('error_code')} field={payload.get('field')}"
            )
        )
        return payload


def _tool_payload(result: Any) -> dict[str, Any]:
    if result.structured_content is not None:
        return dict(result.structured_content)
    parsed = json.loads(result.content[0].text)
    assert isinstance(parsed, dict)
    return parsed


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(f"demo drift detected: {message}")


async def _flow_one(agent: StubAgent) -> None:
    agent.say("-- Flow 1: compare 5,000 USD -> JPY with a 3-day deadline --")
    agent.say(
        "USER: I want to convert 5,000 USD to JPY for tuition and it has to arrive within 3 days."
    )
    comparison = await agent.call(
        COMPARE_TOOL,
        {
            "amount": 5000,
            "source_currency": "USD",
            "target_currency": "JPY",
            "max_delivery_days": 3,
        },
    )
    _expect(comparison["status"] == "ok", "comparison status is ok")
    _expect(comparison["calc_mode"] == "send", "default mode is send")
    _expect(comparison["mid_rate"] == EXPECTED_MID_RATE, "mid rate matches the dated dataset")
    _expect(comparison["max_delivery_days"] == 3, "deadline echoed")
    _expect(comparison["demo_data"] is True and comparison["fees_simulated"] is True, "demo flags")
    _expect("not a quote" in comparison["disclaimer"], "disclaimer included")

    eligible = comparison["eligible"]
    excluded = comparison["excluded"]
    _expect(
        [entry["channel_id"] for entry in eligible] == ["wise", "paypal_xoom"],
        "only Wise and PayPal/Xoom are eligible within 3 days",
    )
    _expect([entry["rank"] for entry in eligible] == [1, 2], "ranks assigned")
    _expect(
        [entry["net_target"] for entry in eligible] == [EXPECTED_WISE_NET, EXPECTED_PAYPAL_NET],
        "eligible net amounts and ordering",
    )
    wise = eligible[0]
    paypal = eligible[1]
    _expect(wise["breakdown"]["tier_rate_percent"] == "0.45", "Wise hits its second tier")
    _expect(wise["breakdown"]["hidden_fx_loss"] == "0.00", "Wise has zero FX loss")
    _expect(wise["breakdown"]["total_cost"] == "23.99", "Wise total cost")
    _expect(paypal["breakdown"]["total_cost"] == "154.84", "PayPal/Xoom total cost")
    _expect(comparison["savings"] == EXPECTED_SAVINGS, "savings = best - worst net")

    for entry in eligible:
        agent.say(
            f"  ELIGIBLE #{entry['rank']} {entry['channel_id']}: net={entry['net_target']} JPY, "
            f"total_cost={entry['breakdown']['total_cost']} USD, "
            f"tier={entry['breakdown']['tier_rate_percent']}%"
        )

    reasons = {entry["channel_id"]: entry for entry in excluded}
    _expect(set(reasons) == {"bank_wire", "credit_card"}, "both excluded channels present")
    bank_wire = reasons["bank_wire"]
    card = reasons["credit_card"]
    _expect(bank_wire["reason_code"] == "TOO_SLOW", "bank wire too slow")
    _expect(
        "exceeds the requested maximum of 3 day(s) by 2 day(s)" in bank_wire["message"],
        "bank wire message states the gap",
    )
    _expect(bank_wire["net_target"] == EXPECTED_BANK_WIRE_NET, "bank wire quote still computed")
    _expect(card["reason_code"] == "DELIVERY_NOT_APPLICABLE", "zero-day card excluded")
    _expect(card["delivery_days_max"] == 0, "card is a zero-day channel")
    _expect(card["net_target"] == EXPECTED_CARD_NET, "card quote still computed")
    for entry in excluded:
        agent.say(
            f"  EXCLUDED {entry['channel_id']}: {entry['reason_code']} - {entry['message']}"
        )
    agent.say(
        f"  SAVINGS: {comparison['savings']} {comparison['savings_currency']} "
        f"({comparison['savings_note']})"
    )
    agent.say(
        "AGENT: Wise lands the most (804,932 JPY); bank wire misses the 3-day deadline by "
        "2 days and credit card is not a delivery channel. Savings vs the worst eligible "
        "channel: 21,167 JPY."
    )

    agent.say("FOLLOW-UP: show me Wise's fee breakdown.")
    detail = await agent.call(
        DETAIL_TOOL,
        {
            "amount": 5000,
            "source_currency": "USD",
            "target_currency": "JPY",
            "channel_id": "wise",
        },
    )
    _expect(detail["status"] == "ok", "detail status ok")
    _expect(detail["calc_mode"] == "send", "detail default mode send")
    _expect(detail["channel"]["id"] == "wise", "detail channel wise")
    _expect(detail["net_target"] == EXPECTED_WISE_NET, "detail net target matches comparison")
    _expect(detail["breakdown"] == EXPECTED_WISE_BREAKDOWN, "detail breakdown matches golden")
    _expect(
        detail["breakdown"] == wise["breakdown"] and detail["net_target"] == wise["net_target"],
        "detail follow-up matches the comparison entry",
    )
    breakdown = detail["breakdown"]
    agent.say(
        f"  BREAKDOWN: fixed={breakdown['fixed_fee']} intermediary={breakdown['intermediary_fee']} "
        f"percentage={breakdown['percentage_fee']} ({breakdown['tier_rate_percent']}%) "
        f"hidden_fx_loss={breakdown['hidden_fx_loss']} total_cost={breakdown['total_cost']} USD "
        f"all_in={breakdown['all_in_percentage']}% effective_rate={breakdown['effective_rate']} "
        f"net_target={detail['net_target']} JPY"
    )
    agent.say("  Detail follow-up matches the comparison breakdown: yes")
    agent.say("")


async def _flow_two_self_heal(agent: StubAgent) -> None:
    agent.say("-- Flow 2: self-healing an invalid first attempt (Chinese alias + ambiguous symbol) --")
    agent.say("USER: Convert 5,000 美金 to ¥ and tell me which channel delivers the most.")
    first = await agent.call(
        COMPARE_TOOL,
        {
            "amount": 5000,
            "source_currency": "美金",
            "target_currency": "¥",
            "max_delivery_days": 3,
        },
    )
    _expect(first["status"] == "validation_error", "ambiguous symbol returns validation_error")
    _expect(first["error_code"] == "AMBIGUOUS_CURRENCY", "ambiguity error code")
    _expect(first["field"] == "target_currency", "offending field")
    _expect(first["received"] == "¥", "received raw value")
    candidates = [option["code"] for option in first["valid_options"]]
    _expect(candidates == ["JPY", "CNY"], "ambiguity candidates are JPY and CNY, never guessed")
    retry = first["retry_instruction"]
    _expect(retry["action"] == "ask_user", "ambiguous symbol requires asking the user")
    _expect(retry["corrected_call"] is None, "no guessed corrected call")
    _expect(len(retry["alternative_calls"]) == 2, "one ready-to-use call per candidate")
    agent.say(f"  MESSAGE: {first['message']}")
    agent.say(
        "  CANDIDATES: "
        + ", ".join(
            f"{option['code']} ({option['chinese_name']})" for option in first["valid_options"]
        )
    )
    agent.say(f"  RETRY GUIDANCE: {retry['message']}")
    agent.say(f"  AGENT ASKS USER: {retry['clarification_question']}")
    agent.say("USER (clarified): JPY")
    chosen_call = next(
        call
        for call in retry["alternative_calls"]
        if call["arguments"]["target_currency"] == "JPY"
    )
    _expect(chosen_call["tool"] == COMPARE_TOOL, "alternative call targets the same tool")
    healed = await agent.call(chosen_call["tool"], chosen_call["arguments"])
    _expect(healed["status"] == "ok", "corrected retry succeeds")
    _expect(healed["target_currency"] == "JPY", "target resolved from the user's choice")
    _expect(healed["eligible"][0]["channel_id"] == "wise", "Wise ranks first after self-heal")
    _expect(healed["eligible"][0]["net_target"] == EXPECTED_WISE_NET, "self-heal output matches")
    _expect(healed["savings"] == EXPECTED_SAVINGS, "self-heal savings matches")
    agent.say(
        f"  HEALED: source={healed['source_currency']} target={healed['target_currency']} "
        f"top={healed['eligible'][0]['channel_id']} net={healed['eligible'][0]['net_target']} JPY "
        f"savings={healed['savings']} JPY"
    )
    agent.say("  SELF-HEAL SUCCEEDED after one user clarification")
    agent.say("")


async def _flow_two_escalation(agent: StubAgent) -> None:
    agent.say("-- Flow 2b: a second failure must escalate to the user instead of looping --")
    agent.say("USER: Convert 5,000 usd to usd.")
    arguments: dict[str, Any] = {
        "amount": 5000,
        "source_currency": "usd",
        "target_currency": "usd",
    }
    first = await agent.call(COMPARE_TOOL, arguments)
    _expect(first["status"] == "validation_error", "lowercase code returns validation_error")
    _expect(first["error_code"] == "INVALID_CURRENCY", "first error code")
    _expect(first["field"] == "source_currency", "first offending field")
    first_retry = first["retry_instruction"]
    _expect(first_retry["action"] == "retry", "first error offers a deterministic retry")
    corrected = first_retry["corrected_call"]
    _expect(corrected is not None and corrected["tool"] == COMPARE_TOOL, "corrected call shape")
    agent.say(
        f"  ERROR {first['error_code']} field={first['field']} received={first['received']} "
        f"action={first_retry['action']}"
    )
    agent.say("  AGENT applies corrected_call once (the single allowed retry).")

    second = await agent.call(corrected["tool"], corrected["arguments"])
    _expect(second["status"] == "validation_error", "second attempt is the second failure")
    _expect(second["error_code"] == "INVALID_CURRENCY", "second error code")
    _expect(second["field"] == "target_currency", "second offending field")
    second_retry = second["retry_instruction"]
    _expect(
        "validation_error" in second_retry["message"],
        "retry message contains escalation guidance for a repeated failure",
    )
    _expect(
        "ask the user" in second_retry["message"].lower(),
        "second-failure guidance tells the agent to ask the user",
    )
    options = second["valid_options"]
    _expect(len(options) == 6, "valid currency options listed for the user")
    agent.say(
        f"  ERROR {second['error_code']} field={second['field']} received={second['received']} "
        f"action={second_retry['action']}"
    )
    agent.say("  SECOND FAILURE: agent stops retrying and does NOT apply another corrected call.")
    labels = ", ".join(f"{option['code']} ({option['chinese_name']})" for option in options)
    agent.say(
        f"  AGENT ASKS USER: The target currency {second['received']!r} was not accepted. "
        f"Which currency should I use: {labels}?"
    )
    agent.say(f"  GUIDANCE USED: {second_retry['message']}")
    agent.say("  ESCALATION COMPLETE: no further tool call was made.")
    agent.say("")


async def _run() -> None:
    server = build_server()
    async with Client(server) as client:
        agent = StubAgent(client)
        agent.say("=== FX Comparator MCP end-to-end demo (offline, deterministic) ===")
        agent.say("")
        await _flow_one(agent)
        await _flow_two_self_heal(agent)
        await _flow_two_escalation(agent)
        agent.say("=== Demo complete: all assertions passed ===")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(_run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
