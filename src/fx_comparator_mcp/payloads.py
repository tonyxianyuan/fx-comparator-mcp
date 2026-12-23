"""Serialisation of domain datasets into JSON-ready response payloads.

Decimal values are always emitted as plain decimal strings (never JSON numbers or floats)
so precision survives any JSON round-trip.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .constants import SHORT_DISCLAIMER
from .models import CurrenciesDataset, CurrencyRecord, MidMarketRates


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


def supported_options_payload(
    currencies: CurrenciesDataset,
    rates: MidMarketRates,
    channels: list[dict[str, Any]] | None = None,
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
        payload["channels"] = channels
    return payload
