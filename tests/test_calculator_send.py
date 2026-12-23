"""Hand-computed golden cases, conservation identities and monotonicity for send mode."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import pytest

from fx_comparator_mcp.calculator import (
    ChannelQuote,
    calculate_send_quote,
    compute_mid_rate,
    minor_unit_quantum,
    quantize_minor,
)
from fx_comparator_mcp.datasets import get_channels, get_currencies, get_mid_market_rates

CURRENCIES = get_currencies()
RATES = get_mid_market_rates()
CHANNELS = get_channels()
CODES = [currency.code for currency in CURRENCIES.currencies]


def _quote(
    channel_id: str,
    amount: str | int,
    source: str,
    target: str,
) -> ChannelQuote:
    return calculate_send_quote(
        amount=Decimal(str(amount)),
        source_currency=source,
        target_currency=target,
        channel=CHANNELS.channel(channel_id),
        rates=RATES,
        currencies=CURRENCIES,
    )


def _assert_fields(quote: ChannelQuote, expected: dict[str, str]) -> None:
    for field, value in expected.items():
        actual = getattr(quote, field)
        assert actual == Decimal(value), f"{field}: expected {value}, got {actual}"


# Hand-computed from docs/spec.md with the 2026-12-23 rate table.
# Example, Wise 5,000 USD -> JPY:
#   mid = 161.7625023413
#   fixed = 1.50 USD, no intermediary fee
#   basis = 4,998.50 USD -> tier 2 (<= 10,000) -> 0.45% -> 22.49325 -> 22.49 USD
#   residual = 4,976.01 USD, spread 0%, net = 4,976.01 * 161.7625023413 = 804,932.xx -> 804,932 JPY
GOLDEN_WISE_5000_USD_JPY = {
    "mid_rate": "161.7625023413",
    "fixed_fee": "1.50",
    "intermediary_fee": "0.00",
    "percentage_fee": "22.49",
    "tier_rate_percent": "0.45",
    "explicit_fees_total": "23.99",
    "residual_principal": "4976.01",
    "fx_spread_percent": "0.00",
    "hidden_fx_loss": "0.00",
    "total_cost": "23.99",
    "net_target": "804932",
    "all_in_percentage": "0.479800",
    "effective_rate": "160.98640000",
}


def test_golden_wise_5000_usd_to_jpy_hits_second_tier_with_zero_fx_loss() -> None:
    quote = _quote("wise", 5000, "USD", "JPY")
    _assert_fields(quote, GOLDEN_WISE_5000_USD_JPY)
    assert quote.tier_rate_percent == Decimal("0.45")
    assert quote.hidden_fx_loss == Decimal("0.00")
    assert quote.calc_mode == "send"
    assert quote.amount_source == Decimal("5000.00")
    assert quote.requested_target is None


def test_golden_bank_wire_5000_usd_to_jpy_fixed_intermediary_and_spread() -> None:
    # 25.00 fixed + 15.00 intermediary = 40.00 explicit; basis 4,960.00;
    # hidden loss = 4,960.00 * 0.8% = 39.68; total 79.68;
    # net = 4,960.00 * 161.7625023413 * 0.992 = 795,923.xx -> 795,923 JPY.
    quote = _quote("bank_wire", 5000, "USD", "JPY")
    _assert_fields(
        quote,
        {
            "mid_rate": "161.7625023413",
            "fixed_fee": "25.00",
            "intermediary_fee": "15.00",
            "percentage_fee": "0.00",
            "tier_rate_percent": "0.00",
            "explicit_fees_total": "40.00",
            "residual_principal": "4960.00",
            "fx_spread_percent": "0.80",
            "hidden_fx_loss": "39.68",
            "total_cost": "79.68",
            "net_target": "795923",
            "all_in_percentage": "1.593600",
            "effective_rate": "159.18460000",
        },
    )


def test_golden_credit_card_5000_usd_to_jpy_percentage_fee_and_spread() -> None:
    # 1.5% cross-border fee = 75.00; residual 4,925.00;
    # hidden loss = 4,925.00 * 0.5% = 24.625 -> 24.63 half-up; total 99.63;
    # net = 4,925.00 * 161.7625023413 * 0.995 = 792,697.xx -> 792,697 JPY.
    quote = _quote("credit_card", 5000, "USD", "JPY")
    _assert_fields(
        quote,
        {
            "fixed_fee": "0.00",
            "intermediary_fee": "0.00",
            "percentage_fee": "75.00",
            "tier_rate_percent": "1.50",
            "explicit_fees_total": "75.00",
            "residual_principal": "4925.00",
            "fx_spread_percent": "0.50",
            "hidden_fx_loss": "24.63",
            "total_cost": "99.63",
            "net_target": "792697",
            "all_in_percentage": "1.992600",
            "effective_rate": "158.53940000",
        },
    )
    assert quote.channel_category == "card_non_delivery"


def test_golden_paypal_xoom_5000_usd_to_jpy_hidden_fx_loss() -> None:
    # 4.99 fixed; residual 4,995.01; spread 3% -> hidden loss 149.8503 -> 149.85;
    # total 154.84; net = 4,995.01 * 161.7625023413 * 0.97 = 783,765.xx -> 783,765 JPY.
    quote = _quote("paypal_xoom", 5000, "USD", "JPY")
    _assert_fields(
        quote,
        {
            "fixed_fee": "4.99",
            "intermediary_fee": "0.00",
            "percentage_fee": "0.00",
            "tier_rate_percent": "0.00",
            "explicit_fees_total": "4.99",
            "residual_principal": "4995.01",
            "fx_spread_percent": "3.00",
            "hidden_fx_loss": "149.85",
            "total_cost": "154.84",
            "net_target": "783765",
            "all_in_percentage": "3.096800",
            "effective_rate": "156.75300000",
        },
    )


def test_golden_tier_boundary_is_inclusive_on_post_fixed_usd_equivalent() -> None:
    # Wise fixed fee 1.50: 1,001.50 - 1.50 = 1,000.00 -> tier 1 (0.65%, up_to 1000 inclusive).
    # 1,001.51 - 1.50 = 1,000.01 -> tier 2 (0.45%).
    at_boundary = _quote("wise", "1001.50", "USD", "JPY")
    _assert_fields(
        at_boundary,
        {
            "tier_rate_percent": "0.65",
            "percentage_fee": "6.50",
            "residual_principal": "993.50",
            "explicit_fees_total": "8.00",
            "net_target": "160711",
        },
    )
    above_boundary = _quote("wise", "1001.51", "USD", "JPY")
    _assert_fields(
        above_boundary,
        {
            "tier_rate_percent": "0.45",
            "percentage_fee": "4.50",
            "residual_principal": "995.51",
            "explicit_fees_total": "6.00",
            "net_target": "161036",
        },
    )


def test_golden_third_tier_applies_above_10000_usd_equivalent() -> None:
    quote = _quote("wise", 25000, "USD", "JPY")
    _assert_fields(
        quote,
        {
            "tier_rate_percent": "0.32",
            "percentage_fee": "80.00",
            "total_cost": "81.50",
            "net_target": "4030879",
            "all_in_percentage": "0.326000",
        },
    )


def test_golden_non_usd_source_converts_usd_fixed_fees_and_spread() -> None:
    # Bank wire, 1,000 EUR -> USD. rates[EUR] = 0.9365049635.
    # fixed = 25 * 0.9365049635 = 23.4126... -> 23.41 EUR
    # intermediary = 15 * 0.9365049635 = 14.0476... -> 14.05 EUR
    # basis/residual = 1,000 - 37.46 = 962.54; spread 0.8% -> 7.70032 -> 7.70;
    # mid EUR->USD = 1/0.9365049635 = 1.0678000000 (10 dp);
    # net = 962.54 * 1.0678 * 0.992 = 1,019.58 USD.
    quote = _quote("bank_wire", 1000, "EUR", "USD")
    _assert_fields(
        quote,
        {
            "mid_rate": "1.0678000000",
            "fixed_fee": "23.41",
            "intermediary_fee": "14.05",
            "percentage_fee": "0.00",
            "explicit_fees_total": "37.46",
            "residual_principal": "962.54",
            "hidden_fx_loss": "7.70",
            "total_cost": "45.16",
            "net_target": "1019.58",
            "all_in_percentage": "4.516000",
            "effective_rate": "1.01958000",
        },
    )


def test_golden_zero_decimal_source_currency_jpy() -> None:
    # Wise, 100,000 JPY -> USD. rates[JPY] = 161.7625023413.
    # fixed = 1.5 * 161.7625023413 = 242.6437... -> 243 JPY; basis 99,757 JPY;
    # basis_usd = 99,757 / 161.7625023413 = 616.68... -> tier 1 0.65%;
    # pct = 99,757 * 0.65% = 648.4205 -> 648; residual 99,109 JPY;
    # mid JPY->USD = 1/161.7625023413 = 0.0061819024;
    # net = 99,109 * 0.0061819024 = 612.68 USD.
    quote = _quote("wise", 100000, "JPY", "USD")
    _assert_fields(
        quote,
        {
            "mid_rate": "0.0061819024",
            "fixed_fee": "243",
            "intermediary_fee": "0",
            "percentage_fee": "648",
            "tier_rate_percent": "0.65",
            "explicit_fees_total": "891",
            "residual_principal": "99109",
            "hidden_fx_loss": "0",
            "total_cost": "891",
            "net_target": "612.68",
            "all_in_percentage": "0.891000",
            "effective_rate": "0.00612680",
        },
    )


def test_fees_are_capped_at_remaining_balance_for_tiny_amounts() -> None:
    # 10 USD through bank wire: fixed raw 25.00 capped to 10.00; intermediary capped to 0;
    # residual 0, net 0, total cost = 10.00 = everything sent.
    quote = _quote("bank_wire", 10, "USD", "JPY")
    _assert_fields(
        quote,
        {
            "fixed_fee": "10.00",
            "intermediary_fee": "0.00",
            "percentage_fee": "0.00",
            "residual_principal": "0.00",
            "hidden_fx_loss": "0.00",
            "total_cost": "10.00",
            "net_target": "0",
            "all_in_percentage": "100.000000",
            "effective_rate": "0.00000000",
        },
    )


@pytest.mark.parametrize("channel_id", ["bank_wire", "wise", "credit_card", "paypal_xoom"])
def test_conservation_identities_hold_for_every_channel(channel_id: str) -> None:
    for amount in (Decimal("100"), Decimal("1000"), Decimal("5000"), Decimal("25000")):
        quote = _quote(channel_id, amount, "USD", "JPY")
        source_minor = 2
        target_minor = 0
        assert (
            quote.fixed_fee + quote.intermediary_fee + quote.percentage_fee
            == quote.explicit_fees_total
        )
        assert quote.explicit_fees_total + quote.hidden_fx_loss == quote.total_cost
        assert quote.explicit_fees_total <= quote.amount_source
        assert quote.net_target >= 0

        implied_total = quote.all_in_percentage / Decimal(100) * quote.amount_source
        assert abs(implied_total - quote.total_cost) <= minor_unit_quantum(source_minor)

        # Mid conversion identity for the residual, with the bound recorded in the spike.
        residual_at_mid = quantize_minor(quote.residual_principal * quote.mid_rate, target_minor)
        hidden_at_mid = quote.hidden_fx_loss * quote.mid_rate
        gap = abs((residual_at_mid - quote.net_target) - hidden_at_mid)
        bound = minor_unit_quantum(target_minor) + minor_unit_quantum(source_minor) * quote.mid_rate / 2
        assert gap <= bound


def test_all_pairs_and_channels_produce_consistent_quotes() -> None:
    for source in CODES:
        for target in CODES:
            if source == target:
                continue
            src_minor = int(CURRENCIES.currency(source).minor_unit)
            for channel in CHANNELS.channels:
                amount = quantize_minor(Decimal("1000"), src_minor)
                quote = calculate_send_quote(
                    amount=amount,
                    source_currency=source,
                    target_currency=target,
                    channel=channel,
                    rates=RATES,
                    currencies=CURRENCIES,
                )
                assert quote.explicit_fees_total + quote.hidden_fx_loss == quote.total_cost
                assert quote.residual_principal >= 0
                assert quote.net_target >= 0
                assert quote.explicit_fees_total <= amount
                assert quote.total_cost <= amount
                assert quote.mid_rate == compute_mid_rate(RATES, source, target)
                # Determinism: recomputing yields identical values.
                again = calculate_send_quote(
                    amount=amount,
                    source_currency=source,
                    target_currency=target,
                    channel=channel,
                    rates=RATES,
                    currencies=CURRENCIES,
                )
                assert again == quote


def test_net_target_is_monotone_non_decreasing_in_amount_for_every_channel() -> None:
    for channel in CHANNELS.channels:
        previous: Decimal | None = None
        for cents in range(1, 3001, 7):
            amount = quantize_minor(Decimal(cents) / Decimal(100), 2)
            quote = calculate_send_quote(
                amount=amount,
                source_currency="USD",
                target_currency="JPY",
                channel=channel,
                rates=RATES,
                currencies=CURRENCIES,
            )
            if previous is not None:
                assert quote.net_target >= previous
            previous = quote.net_target


def test_rounding_is_half_up_not_bankers_rounding() -> None:
    # PayPal/Xoom 5,000 USD: hidden loss raw 149.8503 -> 149.85; credit card 4,925.00 * 0.5%
    # = 24.625 exactly -> half-up gives 24.63 (banker's rounding would give 24.62).
    quote = _quote("credit_card", 5000, "USD", "JPY")
    assert quote.hidden_fx_loss == Decimal("24.63")
    assert Decimal("24.625").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) == Decimal("24.63")
