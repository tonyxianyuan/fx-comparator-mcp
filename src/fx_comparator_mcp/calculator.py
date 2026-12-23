"""Pure deterministic fee and FX calculator.

No I/O, no framework imports, no floats: only ``decimal.Decimal`` arithmetic under
``ROUND_HALF_UP``. The fee order and rounding rules are pinned in ``docs/spec.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext

from fx_comparator_mcp.models import (
    ChannelRecord,
    CurrenciesDataset,
    FeeTier,
    MidMarketRates,
)

MID_RATE_SCALE = Decimal("0.0000000001")
ALL_IN_PERCENT_SCALE = Decimal("0.000001")
EFFECTIVE_RATE_SCALE = Decimal("0.00000001")
WORKING_PRECISION = 28
HUNDRED = Decimal(100)
ONE = Decimal(1)
ZERO = Decimal(0)


@dataclass(frozen=True)
class ChannelQuote:
    """Complete breakdown for one channel and one calculation mode."""

    calc_mode: str
    channel_id: str
    channel_name: str
    channel_category: str
    source_currency: str
    target_currency: str
    amount_source: Decimal
    requested_target: Decimal | None
    net_target: Decimal
    mid_rate: Decimal
    fixed_fee: Decimal
    intermediary_fee: Decimal
    percentage_fee: Decimal
    tier_rate_percent: Decimal
    explicit_fees_total: Decimal
    residual_principal: Decimal
    fx_spread_percent: Decimal
    hidden_fx_loss: Decimal
    total_cost: Decimal
    all_in_percentage: Decimal
    effective_rate: Decimal


def minor_unit_quantum(minor_unit: Decimal | int) -> Decimal:
    """Return the smallest representable amount for a currency minor unit."""

    return Decimal(1).scaleb(-int(minor_unit))


def quantize_minor(value: Decimal, minor_unit: Decimal | int) -> Decimal:
    return value.quantize(minor_unit_quantum(minor_unit), rounding=ROUND_HALF_UP)


def compute_mid_rate(rates: MidMarketRates, source_currency: str, target_currency: str) -> Decimal:
    """Return the 10-decimal mid rate: target units per 1 source unit."""

    with localcontext() as ctx:
        ctx.prec = WORKING_PRECISION
        ctx.rounding = ROUND_HALF_UP
        return (rates.rates[target_currency] / rates.rates[source_currency]).quantize(
            MID_RATE_SCALE, rounding=ROUND_HALF_UP
        )


def usd_amount_to_source(fee_usd: Decimal, source_rate: Decimal, source_minor_unit: Decimal | int) -> Decimal:
    """Convert a USD-denominated fee to the source currency at mid and quantise."""

    with localcontext() as ctx:
        ctx.prec = WORKING_PRECISION
        ctx.rounding = ROUND_HALF_UP
        return quantize_minor(fee_usd * source_rate, source_minor_unit)


def select_tier(channel: ChannelRecord, basis_usd: Decimal) -> FeeTier:
    """Select the fee tier by inclusive upper bound on the post-fixed USD-equivalent."""

    for tier in channel.fee_tiers:
        if tier.up_to_usd is None or basis_usd <= tier.up_to_usd:
            return tier
    raise ValueError(f"channel {channel.id!r} has no open-ended fee tier")


def calculate_send_quote(
    amount: Decimal,
    source_currency: str,
    target_currency: str,
    channel: ChannelRecord,
    rates: MidMarketRates,
    currencies: CurrenciesDataset,
) -> ChannelQuote:
    """Calculate a send-mode quote: given the gross source amount, what lands?"""

    if source_currency == target_currency:
        raise ValueError("source and target currency must differ")
    if amount <= ZERO:
        raise ValueError("amount must be positive")

    source_minor = currencies.currency(source_currency).minor_unit
    target_minor = currencies.currency(target_currency).minor_unit
    source_rate = rates.rates[source_currency]

    with localcontext() as ctx:
        ctx.prec = WORKING_PRECISION
        ctx.rounding = ROUND_HALF_UP

        mid_rate = compute_mid_rate(rates, source_currency, target_currency)
        amount_source = quantize_minor(amount, source_minor)
        balance = amount_source

        # 1. Fixed fee, converted from USD at mid, capped at the remaining balance.
        fixed_raw = usd_amount_to_source(channel.fixed_fee_usd, source_rate, source_minor)
        fixed_charged = min(fixed_raw, balance)
        balance = balance - fixed_charged

        # 2. Intermediary fee, converted from USD at mid, capped at the remaining balance.
        intermediary_raw = usd_amount_to_source(
            channel.intermediary_fee_usd, source_rate, source_minor
        )
        intermediary_charged = min(intermediary_raw, balance)
        balance = balance - intermediary_charged

        # 3. Tiered percentage fee on the post-fixed balance (USD-equivalent at mid).
        basis_source = balance
        basis_usd = basis_source / source_rate
        tier = select_tier(channel, basis_usd)
        percentage_raw = quantize_minor(
            basis_source * tier.rate_percent / HUNDRED, source_minor
        )
        percentage_charged = min(percentage_raw, balance)
        balance = balance - percentage_charged

        # 4. FX conversion at mid * (1 - spread).
        residual = balance
        spread_fraction = channel.fx_spread_percent / HUNDRED
        hidden_fx_loss = quantize_minor(residual * spread_fraction, source_minor)
        net_target = quantize_minor(
            residual * mid_rate * (ONE - spread_fraction), target_minor
        )

        explicit_total = fixed_charged + intermediary_charged + percentage_charged
        total_cost = explicit_total + hidden_fx_loss
        all_in_percentage = (total_cost / amount_source * HUNDRED).quantize(
            ALL_IN_PERCENT_SCALE, rounding=ROUND_HALF_UP
        )
        effective_rate = (net_target / amount_source).quantize(
            EFFECTIVE_RATE_SCALE, rounding=ROUND_HALF_UP
        )

    return ChannelQuote(
        calc_mode="send",
        channel_id=channel.id,
        channel_name=channel.display_name,
        channel_category=channel.category,
        source_currency=source_currency,
        target_currency=target_currency,
        amount_source=amount_source,
        requested_target=None,
        net_target=net_target,
        mid_rate=mid_rate,
        fixed_fee=fixed_charged,
        intermediary_fee=intermediary_charged,
        percentage_fee=percentage_charged,
        tier_rate_percent=tier.rate_percent,
        explicit_fees_total=explicit_total,
        residual_principal=residual,
        fx_spread_percent=channel.fx_spread_percent,
        hidden_fx_loss=hidden_fx_loss,
        total_cost=total_cost,
        all_in_percentage=all_in_percentage,
        effective_rate=effective_rate,
    )
