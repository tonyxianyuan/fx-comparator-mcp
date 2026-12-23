"""Pure deterministic fee and FX calculator.

No I/O, no framework imports, no binary floats: only ``decimal.Decimal`` arithmetic under
``ROUND_HALF_UP``. The fee order, rounding rules and receive inversion are pinned in
``docs/spec.md``. The receive-mode inversion was probed first; results are recorded in
``docs/decisions/spike-receive-inversion.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext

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


@dataclass(frozen=True)
class _SendFigures:
    """Internal send-mode result with the selected tier index for inversion checks."""

    amount_source: Decimal
    net_target: Decimal
    fixed_fee: Decimal
    intermediary_fee: Decimal
    percentage_fee: Decimal
    tier_index: int
    tier_rate_percent: Decimal
    explicit_fees_total: Decimal
    residual_principal: Decimal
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


def select_tier(channel: ChannelRecord, basis_usd: Decimal) -> tuple[int, FeeTier]:
    """Select the fee tier by inclusive upper bound on the post-fixed USD-equivalent."""

    for index, tier in enumerate(channel.fee_tiers):
        if tier.up_to_usd is None or basis_usd <= tier.up_to_usd:
            return index, tier
    raise ValueError(f"channel {channel.id!r} has no open-ended fee tier")


def _evaluate_send(
    amount: Decimal,
    source_minor: Decimal,
    target_minor: Decimal,
    channel: ChannelRecord,
    source_rate: Decimal,
    mid_rate: Decimal,
) -> _SendFigures:
    """Apply the normative send-mode fee order. Caller must hold the Decimal context."""

    amount_source = quantize_minor(amount, source_minor)
    balance = amount_source

    # 1. Fixed fee, converted from USD at mid, capped at the remaining balance.
    fixed_raw = usd_amount_to_source(channel.fixed_fee_usd, source_rate, source_minor)
    fixed_charged = min(fixed_raw, balance)
    balance = balance - fixed_charged

    # 2. Intermediary fee, converted from USD at mid, capped at the remaining balance.
    intermediary_raw = usd_amount_to_source(channel.intermediary_fee_usd, source_rate, source_minor)
    intermediary_charged = min(intermediary_raw, balance)
    balance = balance - intermediary_charged

    # 3. Tiered percentage fee on the post-fixed balance (USD-equivalent at mid).
    basis_source = balance
    basis_usd = basis_source / source_rate
    tier_index, tier = select_tier(channel, basis_usd)
    percentage_raw = quantize_minor(basis_source * tier.rate_percent / HUNDRED, source_minor)
    percentage_charged = min(percentage_raw, balance)
    balance = balance - percentage_charged

    # 4. FX conversion at mid * (1 - spread).
    residual = balance
    spread_fraction = channel.fx_spread_percent / HUNDRED
    hidden_fx_loss = quantize_minor(residual * spread_fraction, source_minor)
    net_target = quantize_minor(residual * mid_rate * (ONE - spread_fraction), target_minor)

    explicit_total = fixed_charged + intermediary_charged + percentage_charged
    total_cost = explicit_total + hidden_fx_loss
    all_in_percentage = (total_cost / amount_source * HUNDRED).quantize(
        ALL_IN_PERCENT_SCALE, rounding=ROUND_HALF_UP
    )
    effective_rate = (net_target / amount_source).quantize(
        EFFECTIVE_RATE_SCALE, rounding=ROUND_HALF_UP
    )
    return _SendFigures(
        amount_source=amount_source,
        net_target=net_target,
        fixed_fee=fixed_charged,
        intermediary_fee=intermediary_charged,
        percentage_fee=percentage_charged,
        tier_index=tier_index,
        tier_rate_percent=tier.rate_percent,
        explicit_fees_total=explicit_total,
        residual_principal=residual,
        hidden_fx_loss=hidden_fx_loss,
        total_cost=total_cost,
        all_in_percentage=all_in_percentage,
        effective_rate=effective_rate,
    )


def _build_quote(
    *,
    calc_mode: str,
    channel: ChannelRecord,
    source_currency: str,
    target_currency: str,
    requested_target: Decimal | None,
    mid_rate: Decimal,
    figures: _SendFigures,
) -> ChannelQuote:
    return ChannelQuote(
        calc_mode=calc_mode,
        channel_id=channel.id,
        channel_name=channel.display_name,
        channel_category=channel.category,
        source_currency=source_currency,
        target_currency=target_currency,
        amount_source=figures.amount_source,
        requested_target=requested_target,
        net_target=figures.net_target,
        mid_rate=mid_rate,
        fixed_fee=figures.fixed_fee,
        intermediary_fee=figures.intermediary_fee,
        percentage_fee=figures.percentage_fee,
        tier_rate_percent=figures.tier_rate_percent,
        explicit_fees_total=figures.explicit_fees_total,
        residual_principal=figures.residual_principal,
        fx_spread_percent=channel.fx_spread_percent,
        hidden_fx_loss=figures.hidden_fx_loss,
        total_cost=figures.total_cost,
        all_in_percentage=figures.all_in_percentage,
        effective_rate=figures.effective_rate,
    )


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
        figures = _evaluate_send(
            amount, source_minor, target_minor, channel, source_rate, mid_rate
        )
    return _build_quote(
        calc_mode="send",
        channel=channel,
        source_currency=source_currency,
        target_currency=target_currency,
        requested_target=None,
        mid_rate=mid_rate,
        figures=figures,
    )


def _tier_source_tick_bounds(
    channel: ChannelRecord,
    tier_index: int,
    base_charges: Decimal,
    source_rate: Decimal,
    tick: Decimal,
) -> tuple[int, int | None]:
    """Integer source-minor tick range where the send formula selects ``tier_index``.

    Tier 0 accepts basis_usd >= 0; later tiers require basis_usd strictly greater than the
    previous inclusive upper threshold. A non-null upper threshold is inclusive.
    """

    with localcontext() as ctx:
        ctx.prec = WORKING_PRECISION
        ctx.rounding = ROUND_HALF_UP
        if tier_index == 0:
            n_min = int((base_charges / tick).to_integral_value(rounding=ROUND_FLOOR))
            n_min = max(n_min, 1)
        else:
            previous = channel.fee_tiers[tier_index - 1].up_to_usd
            if previous is None:  # pragma: no cover - dataset validation forbids this
                raise ValueError("only the last tier may be open-ended")
            lower_source = base_charges + previous * source_rate
            n_min = int((lower_source / tick).to_integral_value(rounding=ROUND_FLOOR)) + 1

        upper = channel.fee_tiers[tier_index].up_to_usd
        if upper is None:
            n_max: int | None = None
        else:
            upper_source = base_charges + upper * source_rate
            n_max = int((upper_source / tick).to_integral_value(rounding=ROUND_FLOOR))
        return n_min, n_max


def calculate_receive_quote(
    target: Decimal,
    source_currency: str,
    target_currency: str,
    channel: ChannelRecord,
    rates: MidMarketRates,
    currencies: CurrenciesDataset,
) -> ChannelQuote:
    """Calculate a receive-mode quote: minimum source amount that delivers ``target``.

    The inverse is solved piecewise per fee tier, using the analytic inverse as a seed and
    verifying minimality with the forward send formula. See docs/spec.md section 3.
    """

    if source_currency == target_currency:
        raise ValueError("source and target currency must differ")
    if target <= ZERO:
        raise ValueError("target amount must be positive")

    source_minor = currencies.currency(source_currency).minor_unit
    target_minor = currencies.currency(target_currency).minor_unit
    source_rate = rates.rates[source_currency]
    tick = minor_unit_quantum(source_minor)

    with localcontext() as ctx:
        ctx.prec = WORKING_PRECISION
        ctx.rounding = ROUND_HALF_UP
        mid_rate = compute_mid_rate(rates, source_currency, target_currency)
        target_amount = quantize_minor(target, target_minor)

        spread_fraction = channel.fx_spread_percent / HUNDRED
        net_factor = mid_rate * (ONE - spread_fraction)
        if net_factor <= ZERO:  # pragma: no cover - dataset validation forbids 100% spread
            raise ValueError("channel spread leaves no convertible value")

        fixed_charge = usd_amount_to_source(channel.fixed_fee_usd, source_rate, source_minor)
        intermediary_charge = usd_amount_to_source(
            channel.intermediary_fee_usd, source_rate, source_minor
        )
        base_charges = fixed_charge + intermediary_charge

        for tier_index, tier in enumerate(channel.fee_tiers):
            n_min, n_max = _tier_source_tick_bounds(
                channel, tier_index, base_charges, source_rate, tick
            )
            if n_max is not None and n_max < n_min:
                continue
            if tier.rate_percent >= HUNDRED:
                # A 100% percentage fee leaves zero residual, so no positive target is reachable.
                continue

            # Piecewise analytic inverse on the same quote side as send.
            residual_needed = target_amount / net_factor
            basis_needed = residual_needed / (ONE - tier.rate_percent / HUNDRED)
            source_needed = basis_needed + base_charges
            n_seed = int((source_needed / tick).to_integral_value(rounding=ROUND_CEILING))

            start = max(n_min, n_seed)
            if n_max is not None and start > n_max:
                start = n_max
            if start < n_min:
                continue

            # Bracket an upward-feasible amount for this tier (rounding can shift by a few ticks).
            upper_n: int | None = None
            probe_n = start
            step = 1
            iterations = 0
            while (n_max is None or probe_n <= n_max) and iterations < 64:
                candidate = _evaluate_send(
                    tick * probe_n, source_minor, target_minor, channel, source_rate, mid_rate
                )
                if candidate.tier_index == tier_index and candidate.net_target >= target_amount:
                    upper_n = probe_n
                    break
                if candidate.tier_index > tier_index:
                    break
                probe_n += step
                step *= 2
                iterations += 1
            if upper_n is None:
                continue

            # Minimal source-minor multiple inside this tier that reaches the target.
            lo, hi = n_min, upper_n
            while lo < hi:
                middle = (lo + hi) // 2
                figures = _evaluate_send(
                    tick * middle, source_minor, target_minor, channel, source_rate, mid_rate
                )
                if figures.tier_index == tier_index and figures.net_target >= target_amount:
                    hi = middle
                else:
                    lo = middle + 1

            chosen = _evaluate_send(
                tick * lo, source_minor, target_minor, channel, source_rate, mid_rate
            )
            if chosen.tier_index != tier_index or chosen.net_target < target_amount:
                continue
            return _build_quote(
                calc_mode="receive",
                channel=channel,
                source_currency=source_currency,
                target_currency=target_currency,
                requested_target=target_amount,
                mid_rate=mid_rate,
                figures=chosen,
            )

    raise ValueError("target amount cannot be reached with the modelled channel tiers")
