"""Spike: probe receive-mode inversion at tier boundaries and upward rounding.

Run before finalising receive-mode implementation:

    uv run python scripts/spikes/receive_inversion_probe.py
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext

from fx_comparator_mcp.calculator import (
    calculate_send_quote,
    compute_mid_rate,
    minor_unit_quantum,
    quantize_minor,
    usd_amount_to_source,
)
from fx_comparator_mcp.datasets import get_channels, get_currencies, get_mid_market_rates

CURRENCIES = get_currencies()
RATES = get_mid_market_rates()
CHANNELS = get_channels()
CODES = [currency.code for currency in CURRENCIES.currencies]


def _net(amount: Decimal, source: str, target: str, channel_id: str) -> Decimal:
    return calculate_send_quote(
        amount=amount,
        source_currency=source,
        target_currency=target,
        channel=CHANNELS.channel(channel_id),
        rates=RATES,
        currencies=CURRENCIES,
    ).net_target


def _minimal_source(
    target_amount: Decimal, source: str, target: str, channel_id: str, upper: Decimal
) -> Decimal:
    src_minor = CURRENCIES.currency(source).minor_unit
    tick = minor_unit_quantum(src_minor)
    lo = 1
    hi = int((upper / tick).to_integral_value(rounding=ROUND_CEILING))
    while lo < hi:
        mid = (lo + hi) // 2
        if _net(tick * mid, source, target, channel_id) >= target_amount:
            hi = mid
        else:
            lo = mid + 1
    return tick * lo


def probe() -> None:
    violations_one_minor = 0
    worst_overshoot_minor_units = Decimal(0)
    worst_case = ""
    boundary_cases = 0
    sample_count = 0
    gap_cases = 0
    worst_gap_overshoot_minor_units = Decimal(0)
    worst_gap_case = ""
    pairs_exceeding_one_target_minor: set[tuple[str, str]] = set()

    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_UP
        for source in CODES:
            src_minor = CURRENCIES.currency(source).minor_unit
            tick = minor_unit_quantum(src_minor)
            for target in CODES:
                if source == target:
                    continue
                tgt_minor = CURRENCIES.currency(target).minor_unit
                tgt_tick = minor_unit_quantum(tgt_minor)
                mid = compute_mid_rate(RATES, source, target)
                for channel in CHANNELS.channels:
                    spread = channel.fx_spread_percent / Decimal(100)
                    step_raw = tick * mid * (Decimal(1) - spread)
                    step_ticks = (step_raw / tgt_tick).to_integral_value(rounding=ROUND_CEILING)
                    bound_ticks = max(step_ticks, Decimal(1))

                    # Candidate targets: round numbers plus values just around tier boundaries.
                    raw_targets: list[Decimal] = [
                        quantize_minor(Decimal("100"), tgt_minor),
                        quantize_minor(Decimal("1000"), tgt_minor),
                        quantize_minor(Decimal("5000"), tgt_minor),
                        quantize_minor(Decimal("25000"), tgt_minor),
                    ]
                    gap_targets: set[Decimal] = set()
                    if channel.id == "wise":
                        for basis_usd in (Decimal("1000.00"), Decimal("10000.00")):
                            for delta in (
                                Decimal("-0.01"),
                                Decimal("0"),
                                Decimal("0.01"),
                            ):
                                boundary_source = quantize_minor(
                                    (basis_usd + delta + channel.fixed_fee_usd) * RATES.rates[source],
                                    src_minor,
                                )
                                if boundary_source > 0:
                                    raw_targets.append(
                                        _net(boundary_source, source, target, channel.id)
                                    )
                            # Target just above the best net reachable in the lower tier:
                            # only the fee-rate drop at the next tick can reach it.
                            base_charges = usd_amount_to_source(
                                channel.fixed_fee_usd, RATES.rates[source], src_minor
                            ) + usd_amount_to_source(
                                channel.intermediary_fee_usd, RATES.rates[source], src_minor
                            )
                            boundary_source_cap = base_charges + basis_usd * RATES.rates[source]
                            n_cap = int(
                                (boundary_source_cap / tick).to_integral_value(rounding=ROUND_FLOOR)
                            )
                            lower_tier_net = _net(tick * n_cap, source, target, channel.id)
                            gap_targets.add(lower_tier_net + tgt_tick)
                        raw_targets.extend(sorted(gap_targets))
                    raw_targets = sorted(set(raw_targets))

                    for target_amount in raw_targets:
                        if target_amount <= 0:
                            continue
                        near_boundary = target_amount not in {
                            quantize_minor(Decimal("100"), tgt_minor),
                            quantize_minor(Decimal("1000"), tgt_minor),
                            quantize_minor(Decimal("5000"), tgt_minor),
                            quantize_minor(Decimal("25000"), tgt_minor),
                        }
                        base_fees = (
                            channel.fixed_fee_usd + channel.intermediary_fee_usd
                        ) * RATES.rates[source]
                        upper_source = quantize_minor(
                            (
                                (target_amount + Decimal("1000"))
                                / max(mid * (Decimal(1) - spread), Decimal("0.000001"))
                                + base_fees
                                + Decimal("1000") * tick
                            )
                            * Decimal("2"),
                            src_minor,
                        ) + tick
                        required = _minimal_source(
                            target_amount, source, target, channel.id, upper_source
                        )
                        achieved = _net(required, source, target, channel.id)
                        before = _net(required - tick, source, target, channel.id)
                        assert achieved >= target_amount, (source, target, channel.id)
                        assert before < target_amount, (source, target, channel.id)
                        overshoot = achieved - target_amount
                        overshoot_ticks = overshoot / tgt_tick
                        is_gap_target = target_amount in gap_targets
                        if is_gap_target:
                            gap_cases += 1
                            if overshoot_ticks > worst_gap_overshoot_minor_units:
                                worst_gap_overshoot_minor_units = overshoot_ticks
                                worst_gap_case = (
                                    f"{source}->{target} {channel.id} target={target_amount} "
                                    f"required={required} net={achieved}"
                                )
                        else:
                            if overshoot_ticks > worst_overshoot_minor_units:
                                worst_overshoot_minor_units = overshoot_ticks
                                worst_case = (
                                    f"{source}->{target} {channel.id} target={target_amount} "
                                    f"required={required} net={achieved}"
                                )
                            assert overshoot_ticks < bound_ticks, (
                                "overshoot exceeds reachable-step bound",
                                source,
                                target,
                                channel.id,
                                target_amount,
                                overshoot_ticks,
                                bound_ticks,
                            )
                        if not is_gap_target and overshoot_ticks >= 1:
                            violations_one_minor += 1
                            pairs_exceeding_one_target_minor.add((source, target))
                        if near_boundary:
                            boundary_cases += 1
                        sample_count += 1

    print(f"samples={sample_count} boundary_cases={boundary_cases}")
    print(
        "pairs_where_overshoot_can_exceed_one_target_minor="
        f"{len(pairs_exceeding_one_target_minor)} of 30"
    )
    examples = ", ".join(f"{a}->{b}" for a, b in sorted(pairs_exceeding_one_target_minor)[:8])
    print(f"examples={examples}")
    print(f"samples_with_overshoot_at_least_one_target_minor={violations_one_minor}")
    print(f"worst_overshoot_in_target_minor_units={worst_overshoot_minor_units}")
    print(f"worst_case={worst_case}")
    print(f"tier_boundary_gap_cases={gap_cases}")
    print(f"worst_gap_overshoot_in_target_minor_units={worst_gap_overshoot_minor_units}")
    print(f"worst_gap_case={worst_gap_case}")
    print("source_minor_step_bound_holds_for_non_gap_samples=True")


if __name__ == "__main__":
    probe()
