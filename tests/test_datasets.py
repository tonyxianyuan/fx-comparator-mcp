"""Tests for the strict datasets and their Pydantic validation boundaries."""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fx_comparator_mcp.datasets import (
    DATA_DIR,
    load_currencies,
    load_mid_market_rates,
)
from fx_comparator_mcp.models import (
    CURRENCY_CODES,
    CurrenciesDataset,
    MidMarketRates,
)


def _raw_currencies() -> dict[str, Any]:
    return json.loads((DATA_DIR / "currencies.json").read_text(encoding="utf-8"))


def _raw_rates() -> dict[str, Any]:
    return json.loads((DATA_DIR / "mid_market_rates.json").read_text(encoding="utf-8"))


def _assert_no_floats(value: Any) -> None:
    assert not isinstance(value, float), f"float leaked into dataset: {value!r}"
    if isinstance(value, dict):
        for item in value.values():
            _assert_no_floats(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_no_floats(item)


def test_packaged_currency_dataset_covers_six_currencies() -> None:
    dataset = load_currencies()
    assert {currency.code for currency in dataset.currencies} == set(CURRENCY_CODES)
    for currency in dataset.currencies:
        assert currency.chinese_name
        assert currency.symbols
        assert currency.aliases
        assert isinstance(currency.minor_unit, Decimal)
        assert currency.minor_unit == currency.minor_unit.to_integral_value()
    minor_units = {currency.code: int(currency.minor_unit) for currency in dataset.currencies}
    assert minor_units == {"USD": 2, "JPY": 0, "CNY": 2, "EUR": 2, "GBP": 2, "HKD": 2}
    assert dataset.currencies[0].code == "USD"


def test_ambiguous_symbol_table_is_explicit() -> None:
    dataset = load_currencies()
    ambiguous = {entry.symbol: entry for entry in dataset.ambiguous_symbols}
    assert set(ambiguous["¥"].candidate_codes) == {"JPY", "CNY"}
    assert set(ambiguous["$"].candidate_codes) == {"USD", "HKD"}
    accepted_keys = {
        key
        for currency in dataset.currencies
        for key in [currency.code, currency.chinese_name, *currency.symbols, *currency.aliases]
    }
    assert not accepted_keys & set(ambiguous)


def test_packaged_mid_market_dataset_is_all_decimal() -> None:
    dataset = load_mid_market_rates()
    assert set(dataset.rates) == set(CURRENCY_CODES)
    assert dataset.rates["USD"] == Decimal("1")
    for rate in dataset.rates.values():
        assert isinstance(rate, Decimal)
        assert rate.is_finite() and rate > 0
    _assert_no_floats(dataset.rates)
    assert dataset.demo_data is True
    assert dataset.as_of.isoformat() == "2026-12-23"
    assert dataset.source_url.startswith("https://")


def test_strict_models_are_frozen_and_forbid_extra_fields() -> None:
    dataset = load_currencies()
    with pytest.raises(ValidationError):
        dataset.source = "mutated"  # type: ignore[misc]
    raw = _raw_currencies()
    raw["unexpected"] = True
    with pytest.raises(ValidationError):
        CurrenciesDataset.model_validate(raw)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: data.pop("source"),
        lambda data: data["currencies"][0].pop("minor_unit"),
        lambda data: data["currencies"][0].__setitem__("minor_unit", "2"),
        lambda data: data["currencies"][0].__setitem__("minor_unit", 2.5),
        lambda data: data["currencies"][0].__setitem__("minor_unit", -1),
        lambda data: data["currencies"][0].__setitem__("aliases", [""]),
        lambda data: data["currencies"][1].__setitem__("code", "USD"),
        lambda data: data["currencies"][1]["aliases"].append("¥"),
        lambda data: data["ambiguous_symbols"][0]["candidate_codes"].append("XYZ"),
        lambda data: data["ambiguous_symbols"][0].__setitem__("candidate_codes", ["USD"]),
        lambda data: data["currencies"].pop(),
    ],
    ids=[
        "missing-source",
        "missing-minor-unit",
        "minor-unit-as-string",
        "minor-unit-as-float",
        "negative-minor-unit",
        "blank-alias",
        "duplicate-code",
        "ambiguous-symbol-in-aliases",
        "unknown-ambiguous-candidate",
        "single-ambiguous-candidate",
        "missing-currency",
    ],
)
def test_malformed_currency_records_are_rejected(mutation: Any) -> None:
    raw = copy.deepcopy(_raw_currencies())
    mutation(raw)
    with pytest.raises(ValidationError):
        CurrenciesDataset.model_validate(raw)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: data["rates"].__setitem__("JPY", "0.65%"),
        lambda data: data["rates"].__setitem__("JPY", 161.76),
        lambda data: data["rates"].__setitem__("JPY", "NaN"),
        lambda data: data["rates"].__setitem__("JPY", "Infinity"),
        lambda data: data["rates"].__setitem__("JPY", "-1.5"),
        lambda data: data["rates"].__setitem__("USD", "1.01"),
        lambda data: data["rates"].pop("HKD"),
        lambda data: data.pop("source_url"),
        lambda data: data.pop("as_of"),
        lambda data: data["rates"].__setitem__("JPY", "1,000"),
        lambda data: data.__setitem__("extra", "field"),
    ],
    ids=[
        "percent-sign-in-rate",
        "float-rate",
        "nan-rate",
        "infinity-rate",
        "negative-rate",
        "non-unit-usd-rate",
        "missing-currency-rate",
        "missing-source-url",
        "missing-as-of",
        "comma-in-rate",
        "extra-field",
    ],
)
def test_malformed_rate_records_are_rejected(mutation: Any) -> None:
    raw = copy.deepcopy(_raw_rates())
    mutation(raw)
    with pytest.raises(ValidationError):
        MidMarketRates.model_validate(raw)


def test_loaders_reject_malformed_files(tmp_path: Path) -> None:
    bad = _raw_rates()
    bad["rates"]["JPY"] = "172.73%"
    path = tmp_path / "bad_rates.json"
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_mid_market_rates(path)

    bad_currencies = _raw_currencies()
    bad_currencies["currencies"][0]["minor_unit"] = 2.0
    cpath = tmp_path / "bad_currencies.json"
    cpath.write_text(json.dumps(bad_currencies), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_currencies(cpath)
