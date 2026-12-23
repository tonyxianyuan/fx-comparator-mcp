"""Strict Pydantic models for the FX comparator datasets.

Every rate, amount and minor unit is represented as :class:`decimal.Decimal`; floats are
rejected at the validation boundary so no binary floating point value can enter the domain.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

CURRENCY_CODES: tuple[str, ...] = ("USD", "JPY", "CNY", "EUR", "GBP", "HKD")
BASE_CURRENCY = "USD"
CHANNEL_IDS: tuple[str, ...] = ("bank_wire", "wise", "credit_card", "paypal_xoom")
FEE_ORDER: tuple[str, ...] = (
    "fixed_fee",
    "intermediary_fee",
    "tiered_percentage_fee",
    "fx_conversion",
)

_DECIMAL_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$")


def _reject_float(value: Any, field_name: str) -> None:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"{field_name} must be a decimal string, not a float or boolean")


def parse_decimal_string(value: Any) -> Decimal:
    """Parse a decimal string (dataset storage format) into a finite ``Decimal``.

    Percent signs, currency symbols, whitespace, exponent notation and bare JSON floats are
    rejected. This is intentionally stricter than ``Decimal(value)`` so malformed records can
    never be silently coerced.
    """

    _reject_float(value, "decimal field")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, str):
        if not _DECIMAL_RE.fullmatch(value):
            raise ValueError(
                f"invalid decimal string {value!r}: expected plain digits such as '0.65' "
                "without percent signs, spaces or other characters"
            )
        result = Decimal(value)
    else:
        raise ValueError(f"expected a decimal string, got {type(value).__name__}")
    if not result.is_finite():
        raise ValueError("decimal value must be finite")
    return result


def parse_minor_unit(value: Any) -> Decimal:
    """Parse a currency minor unit (number of decimal places) as a ``Decimal`` integer."""

    _reject_float(value, "minor_unit")
    if not isinstance(value, int):
        raise ValueError(f"minor_unit must be an integer, got {type(value).__name__}")
    if not 0 <= value <= 4:
        raise ValueError("minor_unit must be between 0 and 4")
    return Decimal(value)


StrictDecimalString = Annotated[Decimal, BeforeValidator(parse_decimal_string)]
MinorUnit = Annotated[Decimal, BeforeValidator(parse_minor_unit)]

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_iso_date(value: Any) -> date:
    """Parse an ISO ``YYYY-MM-DD`` date string; dates and datetimes are not accepted."""

    if not isinstance(value, str) or not _ISO_DATE_RE.fullmatch(value):
        raise ValueError(f"expected an ISO date string YYYY-MM-DD, got {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid calendar date {value!r}") from exc


IsoDate = Annotated[date, BeforeValidator(parse_iso_date)]


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class CurrencyRecord(StrictModel):
    code: str = Field(pattern=r"^[A-Z]{3}$")
    chinese_name: str = Field(min_length=1)
    symbols: list[str] = Field(min_length=1)
    minor_unit: MinorUnit
    aliases: list[str] = Field(min_length=1)

    @field_validator("chinese_name", "symbols", "aliases")
    @classmethod
    def _non_blank(cls, value: Any) -> Any:
        items = value if isinstance(value, list) else [value]
        for item in items:
            if not item or item != item.strip():
                raise ValueError("text values must be non-empty without leading or trailing whitespace")
        if len(set(items)) != len(items):
            raise ValueError("duplicate entries are not allowed")
        return value


class AmbiguousSymbol(StrictModel):
    symbol: str = Field(min_length=1)
    candidate_codes: list[str] = Field(min_length=2)
    note: str = Field(min_length=1)

    @field_validator("candidate_codes")
    @classmethod
    def _unique_candidates(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("candidate_codes must be unique")
        return value


class CurrenciesDataset(StrictModel):
    as_of: IsoDate
    source: str = Field(min_length=1)
    verification_date: IsoDate
    demo_data: bool
    currencies: list[CurrencyRecord] = Field(min_length=1)
    ambiguous_symbols: list[AmbiguousSymbol]

    @model_validator(mode="after")
    def _validate_universe(self) -> CurrenciesDataset:
        if self.verification_date < self.as_of:
            raise ValueError("verification_date must not precede as_of")

        codes = [currency.code for currency in self.currencies]
        if len(set(codes)) != len(codes):
            raise ValueError("currency codes must be unique")
        if set(codes) != set(CURRENCY_CODES):
            raise ValueError(
                f"currency dataset must cover exactly {sorted(CURRENCY_CODES)}, got {sorted(codes)}"
            )

        accepted_keys: dict[str, str] = {}
        for currency in self.currencies:
            keys = [currency.code, currency.chinese_name, *currency.symbols, *currency.aliases]
            for key in keys:
                owner = accepted_keys.get(key)
                if owner is not None and owner != currency.code:
                    raise ValueError(f"lookup key {key!r} is shared by {owner} and {currency.code}")
                accepted_keys[key] = currency.code

        ambiguous_symbols: set[str] = set()
        for entry in self.ambiguous_symbols:
            if entry.symbol in ambiguous_symbols:
                raise ValueError(f"duplicate ambiguous symbol {entry.symbol!r}")
            ambiguous_symbols.add(entry.symbol)
            if entry.symbol in accepted_keys:
                raise ValueError(
                    f"ambiguous symbol {entry.symbol!r} must not also be an accepted currency key"
                )
            unknown = set(entry.candidate_codes) - set(codes)
            if unknown:
                raise ValueError(
                    f"ambiguous symbol {entry.symbol!r} references unknown codes {sorted(unknown)}"
                )
        return self

    def currency(self, code: str) -> CurrencyRecord:
        for currency in self.currencies:
            if currency.code == code:
                return currency
        raise KeyError(code)


class MidMarketRates(StrictModel):
    base_currency: Literal["USD"]
    as_of: IsoDate
    source: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    verification_date: IsoDate
    demo_data: bool
    derivation: str = Field(min_length=1)
    rates: dict[str, StrictDecimalString]

    @model_validator(mode="after")
    def _validate_rates(self) -> MidMarketRates:
        if self.verification_date < self.as_of:
            raise ValueError("verification_date must not precede as_of")
        if set(self.rates) != set(CURRENCY_CODES):
            raise ValueError(
                f"rate table must contain exactly {sorted(CURRENCY_CODES)}, got {sorted(self.rates)}"
            )
        for code, rate in self.rates.items():
            if not rate.is_finite() or rate <= 0:
                raise ValueError(f"rate for {code} must be a positive finite Decimal")
        if self.rates[BASE_CURRENCY] != Decimal(1):
            raise ValueError("the base currency USD must have a rate of exactly 1")
        return self


class FeeTier(StrictModel):
    up_to_usd: StrictDecimalString | None
    rate_percent: StrictDecimalString

    @model_validator(mode="after")
    def _validate_tier(self) -> FeeTier:
        if self.up_to_usd is not None and self.up_to_usd <= 0:
            raise ValueError("tier up_to_usd must be positive when present")
        if self.rate_percent < 0 or self.rate_percent > 100:
            raise ValueError("tier rate_percent must be between 0 and 100")
        return self


class ChannelRecord(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    display_name: str = Field(min_length=1)
    category: Literal["delivery", "card_non_delivery"]
    fixed_fee_usd: StrictDecimalString
    intermediary_fee_usd: StrictDecimalString
    fee_tiers: list[FeeTier] = Field(min_length=1)
    fx_spread_percent: StrictDecimalString
    delivery_days_min: int = Field(ge=0)
    delivery_days_max: int = Field(ge=0)
    source_url: str = Field(min_length=1)
    verified_at: IsoDate
    fee_note: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_channel(self) -> ChannelRecord:
        if self.fixed_fee_usd < 0:
            raise ValueError("fixed_fee_usd must be non-negative")
        if self.intermediary_fee_usd < 0:
            raise ValueError("intermediary_fee_usd must be non-negative")
        if self.fx_spread_percent < 0 or self.fx_spread_percent >= 100:
            raise ValueError("fx_spread_percent must be in [0, 100)")
        if self.delivery_days_max < self.delivery_days_min:
            raise ValueError("delivery_days_max must be >= delivery_days_min")
        if self.category == "card_non_delivery" and self.delivery_days_max != 0:
            raise ValueError("card_non_delivery channels must have a maximum delivery of 0 days")
        if self.category == "delivery" and self.delivery_days_max < 1:
            raise ValueError("delivery channels must have a positive maximum delivery time")

        tiers = self.fee_tiers
        if tiers[-1].up_to_usd is not None:
            raise ValueError("the last fee tier must be open-ended (up_to_usd = null)")
        previous_threshold = Decimal(0)
        for tier in tiers[:-1]:
            if tier.up_to_usd is None:
                raise ValueError("only the last fee tier may be open-ended")
            if tier.up_to_usd <= previous_threshold:
                raise ValueError("fee tier thresholds must be strictly increasing")
            previous_threshold = tier.up_to_usd
        return self


class ChannelsDataset(StrictModel):
    as_of: IsoDate
    source: str = Field(min_length=1)
    verification_date: IsoDate
    demo_data: bool
    fee_order: list[str]
    rounding_rule: str = Field(min_length=1)
    tier_basis: str = Field(min_length=1)
    channels: list[ChannelRecord] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_channels(self) -> ChannelsDataset:
        if self.verification_date < self.as_of:
            raise ValueError("verification_date must not precede as_of")
        if tuple(self.fee_order) != FEE_ORDER:
            raise ValueError(f"fee_order must be exactly {list(FEE_ORDER)}")
        ids = [channel.id for channel in self.channels]
        if len(set(ids)) != len(ids):
            raise ValueError("channel ids must be unique")
        if set(ids) != set(CHANNEL_IDS):
            raise ValueError(
                f"channel dataset must cover exactly {sorted(CHANNEL_IDS)}, got {sorted(ids)}"
            )
        return self

    def channel(self, channel_id: str) -> ChannelRecord:
        for channel in self.channels:
            if channel.id == channel_id:
                return channel
        raise KeyError(channel_id)
