"""MCP server surface: resources and tools, and nothing else.

The transport is stdio. All computation happens in pure modules; this module only loads
validated datasets, adapts payloads to JSON and registers MCP resources and tools.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from fx_comparator_mcp.calculator import calculate_receive_quote, calculate_send_quote
from fx_comparator_mcp.comparison import compare_channels
from fx_comparator_mcp.constants import SERVER_INSTRUCTIONS, SERVER_NAME, SERVER_VERSION
from fx_comparator_mcp.datasets import get_channels, get_currencies, get_mid_market_rates
from fx_comparator_mcp.payloads import (
    channel_detail_payload,
    channels_payload,
    comparison_payload,
    currencies_payload,
    mid_market_rates_payload,
    supported_options_payload,
)
from fx_comparator_mcp.validation import (
    ToolValidationError,
    resolve_amount,
    resolve_calc_mode,
    resolve_channel,
    resolve_currency,
    resolve_delivery_days,
    resolve_same_currency,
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
    channels = get_channels()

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

    @server.resource(
        "fx://channels",
        name="channels",
        title="Channel fee structures",
        description=(
            "The four modelled transfer channels with explicit fee order, fixed and "
            "intermediary fees, tiered percentage fee thresholds and basis, FX spread, "
            "delivery time range, category and provenance. All fees are simulated."
        ),
        mime_type="application/json",
    )
    def channels_resource() -> str:
        return _json_text(channels_payload(channels))

    @server.tool(
        name="list_supported_options",
        title="List supported options",
        description=(
            "List the six supported currencies with Chinese names, symbols, minor units and "
            "aliases, the ambiguous-symbol table, the mid-market rate date and provenance, "
            "and the available transfer channels. Use this when a request is ambiguous so "
            "the user can choose instead of guessing."
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def list_supported_options() -> dict[str, Any]:
        return supported_options_payload(currencies, rates, channels)

    @server.tool(
        name="calculate_channel_detail",
        title="Calculate one channel's transfer cost",
        description=(
            "Calculate the complete, auditable cost breakdown for one transfer channel. "
            "The LLM only extracts amount, source currency, target currency, channel id and "
            "optional calc_mode ('send' by default: amount is the source amount sent; "
            "'receive': amount is the target amount the recipient must receive) from the "
            "user; never compute exchange rates, fees or spreads yourself. Returns "
            "explicit fees in the source currency, hidden FX loss, total cost, all-in "
            "percentage, effective rate, mid-market rate, rate date, source provenance and "
            "disclaimer. Simulated fees; channel names are used nominatively only."
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def calculate_channel_detail(
        amount: Any,
        source_currency: str,
        target_currency: str,
        channel_id: str,
        calc_mode: str = "send",
    ) -> dict[str, Any]:
        tool_name = "calculate_channel_detail"
        arguments: dict[str, Any] = {
            "amount": amount,
            "source_currency": source_currency,
            "target_currency": target_currency,
            "channel_id": channel_id,
            "calc_mode": calc_mode,
        }
        try:
            source_code = resolve_currency(
                source_currency,
                "source_currency",
                currencies,
                tool_name=tool_name,
                arguments=arguments,
            )
            arguments["source_currency"] = source_code
            target_code = resolve_currency(
                target_currency,
                "target_currency",
                currencies,
                tool_name=tool_name,
                arguments=arguments,
            )
            arguments["target_currency"] = target_code
            resolve_same_currency(
                source_code,
                target_code,
                target_currency,
                currencies,
                tool_name=tool_name,
                arguments=arguments,
            )
            channel_code = resolve_channel(
                channel_id,
                "channel_id",
                channels,
                tool_name=tool_name,
                arguments=arguments,
            )
            arguments["channel_id"] = channel_code
            mode = resolve_calc_mode(
                calc_mode, "calc_mode", tool_name=tool_name, arguments=arguments
            )
            arguments["calc_mode"] = mode
            precision_currency = currencies.currency(
                source_code if mode == "send" else target_code
            )
            amount_decimal = resolve_amount(
                amount,
                "amount",
                precision_currency,
                tool_name=tool_name,
                arguments=arguments,
            )
            channel = channels.channel(channel_code)
            if mode == "receive":
                quote = calculate_receive_quote(
                    target=amount_decimal,
                    source_currency=source_code,
                    target_currency=target_code,
                    channel=channel,
                    rates=rates,
                    currencies=currencies,
                )
            else:
                quote = calculate_send_quote(
                    amount=amount_decimal,
                    source_currency=source_code,
                    target_currency=target_code,
                    channel=channel,
                    rates=rates,
                    currencies=currencies,
                )
        except ToolValidationError as exc:
            return exc.issue.to_envelope()
        return channel_detail_payload(quote, rates)

    @server.tool(
        name="compare_transfer_channels",
        title="Compare transfer channels against a deadline",
        description=(
            "Compare all four modelled transfer channels for an amount between two "
            "currencies, optionally constrained by max_delivery_days (0-365, optional; omit "
            "for no deadline) and calc_mode ('send' by default: amount is the source amount "
            "sent; 'receive': amount is the target amount the recipient must receive). The "
            "LLM only extracts amount, source currency, target currency and the optional "
            "maximum delivery days from the user; never compute exchange rates, fees or "
            "spreads yourself. Returns eligible channels sorted by net target amount "
            "descending, excluded channels with a reason code and explanation (zero-day "
            "credit cards are always excluded as DELIVERY_NOT_APPLICABLE, slow channels as "
            "TOO_SLOW), the savings of the best eligible channel over the worst eligible "
            "one, and rate provenance. Simulated fees; channel names are used nominatively "
            "only."
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def compare_transfer_channels(
        amount: Any,
        source_currency: str,
        target_currency: str,
        max_delivery_days: Any = None,
        calc_mode: str = "send",
    ) -> dict[str, Any]:
        tool_name = "compare_transfer_channels"
        arguments: dict[str, Any] = {
            "amount": amount,
            "source_currency": source_currency,
            "target_currency": target_currency,
            "max_delivery_days": max_delivery_days,
            "calc_mode": calc_mode,
        }
        try:
            source_code = resolve_currency(
                source_currency,
                "source_currency",
                currencies,
                tool_name=tool_name,
                arguments=arguments,
            )
            arguments["source_currency"] = source_code
            target_code = resolve_currency(
                target_currency,
                "target_currency",
                currencies,
                tool_name=tool_name,
                arguments=arguments,
            )
            arguments["target_currency"] = target_code
            resolve_same_currency(
                source_code,
                target_code,
                target_currency,
                currencies,
                tool_name=tool_name,
                arguments=arguments,
            )
            mode = resolve_calc_mode(
                calc_mode, "calc_mode", tool_name=tool_name, arguments=arguments
            )
            arguments["calc_mode"] = mode
            delivery_days = resolve_delivery_days(
                max_delivery_days,
                "max_delivery_days",
                tool_name=tool_name,
                arguments=arguments,
            )
            arguments["max_delivery_days"] = delivery_days
            precision_currency = currencies.currency(
                source_code if mode == "send" else target_code
            )
            amount_decimal = resolve_amount(
                amount,
                "amount",
                precision_currency,
                tool_name=tool_name,
                arguments=arguments,
            )
            result = compare_channels(
                amount=amount_decimal,
                source_currency=source_code,
                target_currency=target_code,
                max_delivery_days=delivery_days,
                calc_mode=mode,
                channels=channels,
                rates=rates,
                currencies=currencies,
            )
        except ToolValidationError as exc:
            return exc.issue.to_envelope()
        return comparison_payload(result, rates)

    return server


# Module-level instance for `mcp run` / `mcp dev` and Inspector tooling.
mcp = build_server()


def main() -> None:
    """Console entry point: run the MCP server over stdio."""

    mcp.run()
