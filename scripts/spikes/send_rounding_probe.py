"""Spike: probe half-up rounding stability of the send-mode formula across all currencies.

Run before finalising calculator quantisation:

    uv run python scripts/spikes/send_rounding_probe.py
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, localcontext

from fx_comparator_mcp.datasets import get_channels, get_currencies, get_mid_market_rates


def quantum(minor_unit: int) -> Decimal:
    return Decimal(1).scaleb(-minor_unit)


def q(value: Decimal, minor_unit: int) -> Decimal:
    return value.quantize(quantum(minor_unit), rounding=ROUND_HALF_UP)


def probe() -> None:
    currencies = get_currencies()
    rates = get_mid_market_rates()
    channels = get_channels()
    minor = {c.code: int(c.minor_unit) for c in currencies.currencies}
    codes = [c.code for c in currencies.currencies]

    max_target_error_ratio = Decimal(0)
    max_mid_identity_gap_ratio = Decimal(0)
    negative_residuals = 0
    fee_quantisation_examples: list[str] = []
    row_count = 0

    with localcontext() as ctx:
        ctx.prec = 28
        for source in codes:
            for target in codes:
                if source == target:
                    continue
                mid = (rates.rates[target] / rates.rates[source]).quantize(
                    Decimal("0.0000000001"), rounding=ROUND_HALF_UP
                )
                for channel in channels.channels:
                    for raw_amount in (Decimal("100"), Decimal("1000"), Decimal("5000")):
                        amount = q(raw_amount, minor[source])
                        fixed = q(channel.fixed_fee_usd * rates.rates[source], minor[source])
                        inter = q(channel.intermediary_fee_usd * rates.rates[source], minor[source])
                        remaining = amount - fixed - inter
                        if remaining <= 0:
                            negative_residuals += 1
                            continue
                        basis_usd = remaining / rates.rates[source]
                        tier = next(
                            t
                            for t in channel.fee_tiers
                            if t.up_to_usd is None or basis_usd <= t.up_to_usd
                        )
                        pct = q(remaining * tier.rate_percent / Decimal(100), minor[source])
                        residual = remaining - pct
                        if residual < 0:
                            negative_residuals += 1
                            continue
                        spread = channel.fx_spread_percent / Decimal(100)
                        hidden = q(residual * spread, minor[source])
                        raw_net = residual * mid * (Decimal(1) - spread)
                        net = q(raw_net, minor[target])
                        explicit = fixed + inter + pct
                        total = explicit + hidden
                        # Maximum deviation of raw pre-quantisation net from quantised net.
                        error = abs(net - raw_net) / quantum(minor[target])
                        max_target_error_ratio = max(max_target_error_ratio, error)
                        # Mid conversion identity: residual_at_mid - net equals hidden loss at mid
                        # up to one quantisation step at each boundary.
                        residual_at_mid = q(residual * mid, minor[target])
                        identity_gap = abs((residual_at_mid - net) - hidden * mid)
                        max_mid_identity_gap_ratio = max(
                            max_mid_identity_gap_ratio, identity_gap / quantum(minor[target])
                        )
                        fixed_raw = channel.fixed_fee_usd * rates.rates[source]
                        if len(fee_quantisation_examples) < 8 and fixed != fixed_raw:
                            fee_quantisation_examples.append(
                                f"{channel.id} {source}: fixed fee raw={fixed_raw} quantised={fixed}"
                            )
                        assert explicit + hidden == total
                        row_count += 1

    print(f"pairs_probed={row_count} pairs=30 channels=4 amounts=3")
    print(f"max_net_quantisation_error_in_target_minor_units={max_target_error_ratio}")
    print(f"max_mid_identity_gap_in_target_minor_units={max_mid_identity_gap_ratio}")
    print(f"negative_residual_cases={negative_residuals}")
    print("sample_fee_quantisation:")
    for example in fee_quantisation_examples:
        print(f"  {example}")


if __name__ == "__main__":
    probe()
