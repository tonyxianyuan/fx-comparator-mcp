"""Serialisation of domain datasets into JSON-ready response payloads.

Decimal values are always emitted as plain decimal strings (never JSON numbers or floats)
so precision survives any JSON round-trip.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .calculator import ChannelQuote
from .comparison import ComparisonResult
from .constants import SHORT_DISCLAIMER
from .models import (
    ChannelRecord,
    ChannelsDataset,
    CurrenciesDataset,
    CurrencyRecord,
    MidMarketRates,
)

FEES_SIMULATED_NOTE = (
    "All channel fees, spreads and delivery times are simulated values for learning; "
    "channel names are used nominatively only."
)


def decimal_str(value: Decimal) -> str:
    """Format a Decimal as a plain string without exponent notation."""

    return format(value, "f")


def date_str(value: date) -> str:
    return value.isoformat()


def currency_payload(currency: CurrencyRecord) -> dict[str, Any]:
    return {
        "code": currency.code,
        "chinese_name": currency.chinese_name,
        "symbols": list(currency.symbols),
        "minor_unit": decimal_str(currency.minor_unit),
        "aliases": list(currency.aliases),
    }


def currencies_payload(dataset: CurrenciesDataset) -> dict[str, Any]:
    return {
        "status": "ok",
        "as_of": date_str(dataset.as_of),
        "verification_date": date_str(dataset.verification_date),
        "source": dataset.source,
        "demo_data": dataset.demo_data,
        "disclaimer": SHORT_DISCLAIMER,
        "currencies": [currency_payload(currency) for currency in dataset.currencies],
        "ambiguous_symbols": [
            {
                "symbol": entry.symbol,
                "candidate_codes": list(entry.candidate_codes),
                "note": entry.note,
            }
            for entry in dataset.ambiguous_symbols
        ],
    }


def mid_market_rates_payload(dataset: MidMarketRates) -> dict[str, Any]:
    return {
        "status": "ok",
        "base_currency": dataset.base_currency,
        "as_of": date_str(dataset.as_of),
        "verification_date": date_str(dataset.verification_date),
        "source": dataset.source,
        "source_url": dataset.source_url,
        "derivation": dataset.derivation,
        "demo_data": dataset.demo_data,
        "disclaimer": SHORT_DISCLAIMER,
        "rates": {code: decimal_str(rate) for code, rate in dataset.rates.items()},
    }


def channel_payload(channel: ChannelRecord) -> dict[str, Any]:
    return {
        "id": channel.id,
        "display_name": channel.display_name,
        "category": channel.category,
        "fixed_fee_usd": decimal_str(channel.fixed_fee_usd),
        "intermediary_fee_usd": decimal_str(channel.intermediary_fee_usd),
        "fee_tiers": [
            {
                "up_to_usd": None if tier.up_to_usd is None else decimal_str(tier.up_to_usd),
                "rate_percent": decimal_str(tier.rate_percent),
            }
            for tier in channel.fee_tiers
        ],
        "fx_spread_percent": decimal_str(channel.fx_spread_percent),
        "delivery_days_min": channel.delivery_days_min,
        "delivery_days_max": channel.delivery_days_max,
        "source_url": channel.source_url,
        "verified_at": date_str(channel.verified_at),
        "fee_note": channel.fee_note,
    }


def channel_option_payload(channel: ChannelRecord) -> dict[str, Any]:
    """Compact channel entry for ``list_supported_options``."""

    return {
        "id": channel.id,
        "display_name": channel.display_name,
        "category": channel.category,
        "delivery_days_min": channel.delivery_days_min,
        "delivery_days_max": channel.delivery_days_max,
    }


def channels_payload(dataset: ChannelsDataset) -> dict[str, Any]:
    return {
        "status": "ok",
        "as_of": date_str(dataset.as_of),
        "verification_date": date_str(dataset.verification_date),
        "source": dataset.source,
        "demo_data": dataset.demo_data,
        "fees_simulated": True,
        "fee_order": list(dataset.fee_order),
        "rounding_rule": dataset.rounding_rule,
        "tier_basis": dataset.tier_basis,
        "disclaimer": SHORT_DISCLAIMER,
        "fees_note": FEES_SIMULATED_NOTE,
        "channels": [channel_payload(channel) for channel in dataset.channels],
    }


def supported_options_payload(
    currencies: CurrenciesDataset,
    rates: MidMarketRates,
    channels: ChannelsDataset | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": "ok",
        "as_of": date_str(rates.as_of),
        "source": rates.source,
        "source_url": rates.source_url,
        "demo_data": rates.demo_data,
        "disclaimer": SHORT_DISCLAIMER,
        "currencies": [currency_payload(currency) for currency in currencies.currencies],
        "ambiguous_symbols": [
            {
                "symbol": entry.symbol,
                "candidate_codes": list(entry.candidate_codes),
                "note": entry.note,
            }
            for entry in currencies.ambiguous_symbols
        ],
    }
    if channels is not None:
        payload["channels"] = [
            channel_option_payload(channel) for channel in channels.channels
        ]
    return payload


def breakdown_payload(quote: ChannelQuote) -> dict[str, str]:
    return {
        "fixed_fee": decimal_str(quote.fixed_fee),
        "intermediary_fee": decimal_str(quote.intermediary_fee),
        "percentage_fee": decimal_str(quote.percentage_fee),
        "tier_rate_percent": decimal_str(quote.tier_rate_percent),
        "explicit_fees_total": decimal_str(quote.explicit_fees_total),
        "residual_principal": decimal_str(quote.residual_principal),
        "fx_spread_percent": decimal_str(quote.fx_spread_percent),
        "hidden_fx_loss": decimal_str(quote.hidden_fx_loss),
        "total_cost": decimal_str(quote.total_cost),
        "all_in_percentage": decimal_str(quote.all_in_percentage),
        "effective_rate": decimal_str(quote.effective_rate),
    }


def quote_summary_payload(channel: ChannelRecord, quote: ChannelQuote) -> dict[str, Any]:
    """Compact channel quote entry shared by comparison eligible/excluded lists."""

    entry: dict[str, Any] = {
        "channel_id": channel.id,
        "channel_name": channel.display_name,
        "channel_category": channel.category,
        "delivery_days_min": channel.delivery_days_min,
        "delivery_days_max": channel.delivery_days_max,
        "amount_source": decimal_str(quote.amount_source),
        "net_target": decimal_str(quote.net_target),
        "breakdown": breakdown_payload(quote),
    }
    if quote.requested_target is not None:
        entry["requested_target"] = decimal_str(quote.requested_target)
    return entry


def comparison_payload(result: ComparisonResult, rates: MidMarketRates) -> dict[str, Any]:
    eligible_entries: list[dict[str, Any]] = []
    for eligible in result.eligible:
        entry = quote_summary_payload(eligible.channel, eligible.quote)
        entry["rank"] = eligible.rank
        eligible_entries.append(entry)

    excluded_entries: list[dict[str, Any]] = []
    for excluded in result.excluded:
        entry = quote_summary_payload(excluded.channel, excluded.quote)
        entry["reason_code"] = excluded.reason_code
        entry["message"] = excluded.message
        excluded_entries.append(entry)

    return {
        "status": "ok",
        "calc_mode": result.calc_mode,
        "source_currency": result.source_currency,
        "target_currency": result.target_currency,
        "amount": decimal_str(result.amount),
        "amount_currency": result.amount_currency,
        "max_delivery_days": result.max_delivery_days,
        "mid_rate": decimal_str(result.mid_rate),
        "eligible": eligible_entries,
        "excluded": excluded_entries,
        "savings": None if result.savings is None else decimal_str(result.savings),
        "savings_currency": result.savings_currency,
        "savings_note": result.savings_note,
        "as_of": date_str(rates.as_of),
        "source": rates.source,
        "source_url": rates.source_url,
        "demo_data": rates.demo_data,
        "fees_simulated": True,
        "fees_note": FEES_SIMULATED_NOTE,
        "disclaimer": SHORT_DISCLAIMER,
    }


def channel_detail_payload(
    quote: ChannelQuote,
    rates: MidMarketRates,
) -> dict[str, Any]:
    """Serialise a calculator quote into the stable ``calculate_channel_detail`` shape."""

    payload: dict[str, Any] = {
        "status": "ok",
        "calc_mode": quote.calc_mode,
        "channel": {
            "id": quote.channel_id,
            "display_name": quote.channel_name,
            "category": quote.channel_category,
        },
        "source_currency": quote.source_currency,
        "target_currency": quote.target_currency,
        "amount_source": decimal_str(quote.amount_source),
        "net_target": decimal_str(quote.net_target),
        "mid_rate": decimal_str(quote.mid_rate),
        "breakdown": breakdown_payload(quote),
        "as_of": date_str(rates.as_of),
        "source": rates.source,
        "source_url": rates.source_url,
        "demo_data": rates.demo_data,
        "fees_simulated": True,
        "fees_note": FEES_SIMULATED_NOTE,
        "disclaimer": SHORT_DISCLAIMER,
    }
    if quote.requested_target is not None:
        payload["requested_target"] = decimal_str(quote.requested_target)
    return payload
