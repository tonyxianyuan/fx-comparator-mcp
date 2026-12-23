"""Golden cases and round-trip properties for receive-mode inversion."""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from fx_comparator_mcp.calculator import (
    ChannelQuote,
    calculate_receive_quote,
    calculate_send_quote,
    minor_unit_quantum,
    quantize_minor,
    usd_amount_to_source,
)
from fx_comparator_mcp.datasets import get_channels, get_currencies, get_mid_market_rates

CURRENCIES = get_currencies()
RATES = get_mid_market_rates()
CHANNELS = get_channels()
CODES = [currency.code for currency in CURRENCIES.currencies]


def _receive(channel_id: str, target: str | int, source: str, target_currency: str) -> ChannelQuote:
    return calculate_receive_quote(
        target=Decimal(str(target)),
        source_currency=source,
        target_currency=target_currency,
        channel=CHANNELS.channel(channel_id),
        rates=RATES,
        currencies=CURRENCIES,
    )


def _send(channel_id: str, amount: Decimal, source: str, target_currency: str) -> ChannelQuote:
    return calculate_send_quote(
        amount=amount,
        source_currency=source,
        target_currency=target_currency,
        channel=CHANNELS.channel(channel_id),
        rates=RATES,
        currencies=CURRENCIES,
    )


def _assert_fields(quote: ChannelQuote, expected: dict[str, str]) -> None:
    for field, value in expected.items():
        actual = getattr(quote, field)
        assert actual == Decimal(value), f"{field}: expected {value}, got {actual}"


# Hand-computed: Wise, recipient must receive 100,000 JPY from USD.
#   residual needed = 100,000 / 161.7625023413 = 618.19 USD (tier 1, 0.65%)
#   percentage fee = 618.19 * 0.65% = 4.018... -> inverse needs basis = 618.19 / 0.9935 = 622.23
#   required source = 622.23 + 1.50 = 623.73 USD
#   forward check: fixed 1.50, basis 622.23, pct = 622.23 * 0.65% = 4.044495 -> 4.04,
#   residual 618.19, net = 618.19 * 161.7625023413 = 99,999.96 -> 100,000 JPY.
GOLDEN_WISE_USD_TO_JPY_100000 = {
    "amount_source": "623.73",
    "requested_target": "100000",
    "net_target": "100000",
    "mid_rate": "161.7625023413",
    "fixed_fee": "1.50",
    "intermediary_fee": "0.00",
    "percentage_fee": "4.04",
    "tier_rate_percent": "0.65",
    "explicit_fees_total": "5.54",
    "residual_principal": "618.19",
    "fx_spread_percent": "0.00",
    "hidden_fx_loss": "0.00",
    "total_cost": "5.54",
    "all_in_percentage": "0.888205",
    "effective_rate": "160.32578199",
}


def test_golden_receive_wise_usd_to_jpy_100000() -> None:
    quote = _receive("wise", 100000, "USD", "JPY")
    _assert_fields(quote, GOLDEN_WISE_USD_TO_JPY_100000)
    assert quote.calc_mode == "receive"
    assert quote.channel_id == "wise"
    # One source minor unit less must fail to reach the target.
    assert _send("wise", Decimal("623.72"), "USD", "JPY").net_target == Decimal("99998")
    assert _send("wise", Decimal("623.73"), "USD", "JPY").net_target == Decimal("100000")


def test_golden_receive_round_trips_to_exact_send_golden_case() -> None:
    quote = _receive("wise", 804932, "USD", "JPY")
    assert quote.amount_source == Decimal("5000.00")
    assert quote.net_target == Decimal("804932")
    send = _send("wise", Decimal("5000"), "USD", "JPY")
    for field in (
        "mid_rate",
        "fixed_fee",
        "intermediary_fee",
        "percentage_fee",
        "tier_rate_percent",
        "explicit_fees_total",
        "residual_principal",
        "fx_spread_percent",
        "hidden_fx_loss",
        "total_cost",
        "all_in_percentage",
        "effective_rate",
        "net_target",
    ):
        assert getattr(quote, field) == getattr(send, field), field


def test_golden_receive_credit_card_overshoots_by_one_yen() -> None:
    quote = _receive("credit_card", 100000, "USD", "JPY")
    _assert_fields(
        quote,
        {
            "amount_source": "630.76",
            "requested_target": "100000",
            "net_target": "100001",
            "mid_rate": "161.7625023413",
            "fixed_fee": "0.00",
            "intermediary_fee": "0.00",
            "percentage_fee": "9.46",
            "tier_rate_percent": "1.50",
            "explicit_fees_total": "9.46",
            "residual_principal": "621.30",
            "fx_spread_percent": "0.50",
            "hidden_fx_loss": "3.11",
            "total_cost": "12.57",
            "all_in_percentage": "1.992834",
            "effective_rate": "158.54049084",
        },
    )
    assert _send("credit_card", Decimal("630.75"), "USD", "JPY").net_target < Decimal("100000")


def test_golden_receive_bank_wire_eur_to_usd() -> None:
    # Target 100.00 USD from EUR: fixed 23.41 + intermediary 14.05 EUR; residual 94.41 EUR;
    # hidden loss = 94.41 * 0.8% = 0.75528 -> 0.76; total 38.22 EUR;
    # net = 94.41 * 1.0678 * 0.992 = 100.007... -> 100.00 USD.
    quote = _receive("bank_wire", "100.00", "EUR", "USD")
    _assert_fields(
        quote,
        {
            "amount_source": "131.87",
            "requested_target": "100.00",
            "net_target": "100.00",
            "mid_rate": "1.0678000000",
            "fixed_fee": "23.41",
            "intermediary_fee": "14.05",
            "percentage_fee": "0.00",
            "explicit_fees_total": "37.46",
            "residual_principal": "94.41",
            "hidden_fx_loss": "0.76",
            "total_cost": "38.22",
            "all_in_percentage": "28.983089",
            "effective_rate": "0.75832259",
        },
    )


def test_golden_receive_paypal_xoom_gbp_to_jpy_small_target() -> None:
    quote = _receive("paypal_xoom", 1000, "GBP", "JPY")
    _assert_fields(
        quote,
        {
            "amount_source": "8.91",
            "requested_target": "1000",
            "net_target": "1001",
            "mid_rate": "206.4419744341",
            "fixed_fee": "3.91",
            "intermediary_fee": "0.00",
            "percentage_fee": "0.00",
            "explicit_fees_total": "3.91",
            "residual_principal": "5.00",
            "hidden_fx_loss": "0.15",
            "total_cost": "4.06",
            "all_in_percentage": "45.566779",
            "effective_rate": "112.34567901",
        },
    )


def test_tier_boundary_gap_selects_first_tick_of_higher_tier() -> None:
    # Wise USD->JPY: 1,001.50 USD -> basis 1,000.00 -> inclusive tier 1 -> net 160,711 JPY.
    # 1,001.51 USD -> basis 1,000.01 -> tier 2 (0.45%) -> net jumps to 161,036 JPY.
    # Target 160,712 JPY falls in the boundary gap, so the minimum source is 1,001.51 USD.
    lower = _send("wise", Decimal("1001.50"), "USD", "JPY")
    assert lower.tier_rate_percent == Decimal("0.65")
    assert lower.net_target == Decimal("160711")

    quote = _receive("wise", 160712, "USD", "JPY")
    _assert_fields(
        quote,
        {
            "amount_source": "1001.51",
            "requested_target": "160712",
            "net_target": "161036",
            "tier_rate_percent": "0.45",
            "percentage_fee": "4.50",
            "explicit_fees_total": "6.00",
            "residual_principal": "995.51",
            "total_cost": "6.00",
        },
    )
    assert quote.net_target - quote.requested_target == Decimal("324")
    assert _send("wise", Decimal("1001.50"), "USD", "JPY").net_target < quote.requested_target


def test_target_in_lower_tier_stays_in_lower_tier() -> None:
    # Exactly the lower tier's best net must be reached by 1,001.50 USD, not the next tick.
    quote = _receive("wise", 160711, "USD", "JPY")
    assert quote.amount_source == Decimal("1001.50")
    assert quote.tier_rate_percent == Decimal("0.65")


def test_three_tier_cases_invert_piecewise() -> None:
    # Targets that require the second and third Wise tiers.
    second = _receive("wise", 1000000, "USD", "JPY")
    assert second.tier_rate_percent == Decimal("0.45")
    assert second.amount_source == Decimal("6211.34")
    assert second.percentage_fee == Decimal("27.94")
    assert second.residual_principal == Decimal("6181.90")
    assert second.net_target == Decimal("1000000")

    third = _receive("wise", 10000000, "USD", "JPY")
    assert third.tier_rate_percent == Decimal("0.32")
    assert third.net_target >= Decimal("10000000")
    # Within tier 3 the source cent step is 1.6176 JPY: overshoot stays below 2 JPY.
    assert third.net_target - Decimal("10000000") < Decimal("2")
    before_third = _send("wise", third.amount_source - Decimal("0.01"), "USD", "JPY")
    assert before_third.net_target < Decimal("10000000")
    assert before_third.tier_rate_percent == Decimal("0.32")


def test_tier_boundary_gap_targets_across_all_pairs() -> None:
    # For every ordered pair and both Wise tier boundaries, a target one target-minor unit
    # above the best net reachable in the lower tier is reached by the first tick above the
    # boundary, which falls into the higher (cheaper) tier.
    wise = CHANNELS.channel("wise")
    for source in CODES:
        source_minor = CURRENCIES.currency(source).minor_unit
        tick = minor_unit_quantum(source_minor)
        fixed_charge = usd_amount_to_source(wise.fixed_fee_usd, RATES.rates[source], source_minor)
        for target_code in CODES:
            if source == target_code:
                continue
            target_minor = CURRENCIES.currency(target_code).minor_unit
            tgt_tick = minor_unit_quantum(target_minor)
            for boundary, lower_rate in (
                (Decimal("1000.00"), Decimal("0.65")),
                (Decimal("10000.00"), Decimal("0.45")),
            ):
                cap_source = fixed_charge + boundary * RATES.rates[source]
                n_cap = int((cap_source / tick).to_integral_value(rounding=ROUND_FLOOR))
                cap_amount = tick * n_cap
                lower = _send("wise", cap_amount, source, target_code)
                assert lower.tier_rate_percent == lower_rate
                gap_target = lower.net_target + tgt_tick
                quote = _receive("wise", gap_target, source, target_code)
                assert quote.amount_source == cap_amount + tick
                assert quote.net_target >= gap_target
                expected_rate = Decimal("0.45") if lower_rate == Decimal("0.65") else Decimal("0.32")
                assert quote.tier_rate_percent == expected_rate
                assert _send("wise", cap_amount, source, target_code).net_target < gap_target


def test_round_trip_and_minimality_across_all_pairs_and_channels() -> None:
    target_samples = (Decimal("100"), Decimal("1000"), Decimal("5000"))
    for source in CODES:
        source_minor = CURRENCIES.currency(source).minor_unit
        tick = minor_unit_quantum(source_minor)
        for target_code in CODES:
            if source == target_code:
                continue
            target_minor = CURRENCIES.currency(target_code).minor_unit
            tgt_tick = minor_unit_quantum(target_minor)
            for channel in CHANNELS.channels:
                for raw_target in target_samples:
                    target_amount = quantize_minor(raw_target, target_minor)
                    receive_quote = calculate_receive_quote(
                        target=target_amount,
                        source_currency=source,
                        target_currency=target_code,
                        channel=channel,
                        rates=RATES,
                        currencies=CURRENCIES,
                    )
                    required = receive_quote.amount_source
                    assert required % tick == 0
                    assert receive_quote.requested_target == target_amount
                    assert receive_quote.net_target >= target_amount

                    forward = calculate_send_quote(
                        amount=required,
                        source_currency=source,
                        target_currency=target_code,
                        channel=channel,
                        rates=RATES,
                        currencies=CURRENCIES,
                    )
                    assert forward.net_target == receive_quote.net_target
                    assert forward.total_cost == receive_quote.total_cost
                    assert forward.fixed_fee == receive_quote.fixed_fee
                    assert forward.intermediary_fee == receive_quote.intermediary_fee
                    assert forward.percentage_fee == receive_quote.percentage_fee
                    assert forward.hidden_fx_loss == receive_quote.hidden_fx_loss
                    assert forward.residual_principal == receive_quote.residual_principal
                    assert forward.mid_rate == receive_quote.mid_rate
                    assert forward.all_in_percentage == receive_quote.all_in_percentage
                    assert forward.effective_rate == receive_quote.effective_rate

                    # One source minor unit less must not reach the target.
                    before = calculate_send_quote(
                        amount=required - tick,
                        source_currency=source,
                        target_currency=target_code,
                        channel=channel,
                        rates=RATES,
                        currencies=CURRENCIES,
                    )
                    assert before.net_target < target_amount

                    # Within a tier the overshoot is bounded by one reachable source step.
                    if before.tier_rate_percent == forward.tier_rate_percent:
                        step_raw = tick * receive_quote.mid_rate * (
                            Decimal(1) - channel.fx_spread_percent / Decimal(100)
                        )
                        step_ticks = (step_raw / tgt_tick).to_integral_value(rounding=ROUND_CEILING)
                        overshoot = receive_quote.net_target - target_amount
                        assert overshoot < max(step_ticks, Decimal(1)) * tgt_tick


def test_send_to_receive_is_a_consistent_round_trip() -> None:
    for source in CODES:
        src_minor = CURRENCIES.currency(source).minor_unit
        for target_code in CODES:
            if source == target_code:
                continue
            for channel in CHANNELS.channels:
                send_quote = calculate_send_quote(
                    amount=quantize_minor(Decimal("1000"), src_minor),
                    source_currency=source,
                    target_currency=target_code,
                    channel=channel,
                    rates=RATES,
                    currencies=CURRENCIES,
                )
                if send_quote.net_target <= 0:
                    continue
                receive_quote = calculate_receive_quote(
                    target=send_quote.net_target,
                    source_currency=source,
                    target_currency=target_code,
                    channel=channel,
                    rates=RATES,
                    currencies=CURRENCIES,
                )
                assert receive_quote.amount_source <= send_quote.amount_source
                assert receive_quote.net_target >= send_quote.net_target
                assert receive_quote.net_target == calculate_send_quote(
                    amount=receive_quote.amount_source,
                    source_currency=source,
                    target_currency=target_code,
                    channel=channel,
                    rates=RATES,
                    currencies=CURRENCIES,
                ).net_target


# --- Hypothesis property check -----------------------------------------------------------

@settings(max_examples=80, deadline=None)
@given(
    source=st.sampled_from(CODES),
    target_code=st.sampled_from(CODES),
    channel_index=st.integers(min_value=0, max_value=len(CHANNELS.channels) - 1),
    units=st.integers(min_value=1, max_value=200000),
)
def test_property_receive_is_minimal_and_consistent(
    source: str, target_code: str, channel_index: int, units: int
) -> None:
    assume(source != target_code)
    channel = CHANNELS.channels[channel_index]
    target_minor = CURRENCIES.currency(target_code).minor_unit
    target_tick = minor_unit_quantum(target_minor)
    target_amount = quantize_minor(Decimal(units) / Decimal(10) ** int(target_minor), target_minor)
    source_tick = minor_unit_quantum(CURRENCIES.currency(source).minor_unit)

    quote = calculate_receive_quote(
        target=target_amount,
        source_currency=source,
        target_currency=target_code,
        channel=channel,
        rates=RATES,
        currencies=CURRENCIES,
    )
    assert quote.amount_source % source_tick == 0
    assert quote.net_target >= target_amount
    assert quote.requested_target == target_amount

    if quote.amount_source > source_tick:
        before = calculate_send_quote(
            amount=quote.amount_source - source_tick,
            source_currency=source,
            target_currency=target_code,
            channel=channel,
            rates=RATES,
            currencies=CURRENCIES,
        )
        assert before.net_target < target_amount
    else:
        # Required source is the smallest positive tick; zero cannot be sent.
        assert quote.amount_source == source_tick

    forward = calculate_send_quote(
        amount=quote.amount_source,
        source_currency=source,
        target_currency=target_code,
        channel=channel,
        rates=RATES,
        currencies=CURRENCIES,
    )
    assert forward.net_target == quote.net_target
    assert forward.total_cost == quote.total_cost

    if forward.amount_source > source_tick:
        previous = calculate_send_quote(
            amount=forward.amount_source - source_tick,
            source_currency=source,
            target_currency=target_code,
            channel=channel,
            rates=RATES,
            currencies=CURRENCIES,
        )
        if previous.tier_rate_percent == forward.tier_rate_percent:
            step_raw = source_tick * quote.mid_rate * (
                Decimal(1) - channel.fx_spread_percent / Decimal(100)
            )
            step_ticks = (step_raw / target_tick).to_integral_value(rounding=ROUND_CEILING)
            assert quote.net_target - target_amount < max(step_ticks, Decimal(1)) * target_tick
