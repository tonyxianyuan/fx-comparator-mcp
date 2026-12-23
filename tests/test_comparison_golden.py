"""Golden expectations and properties for deadline-aware channel comparison."""

from __future__ import annotations

from decimal import Decimal

from fx_comparator_mcp.comparison import (
    REASON_DELIVERY_NOT_APPLICABLE,
    REASON_TOO_SLOW,
    SAVINGS_NOTE_MULTIPLE,
    SAVINGS_NOTE_NONE,
    SAVINGS_NOTE_SINGLE,
    ComparisonResult,
    compare_channels,
)
from fx_comparator_mcp.datasets import get_channels, get_currencies, get_mid_market_rates

CURRENCIES = get_currencies()
RATES = get_mid_market_rates()
CHANNELS = get_channels()
CODES = [currency.code for currency in CURRENCIES.currencies]


def _compare(
    amount: str | int = 5000,
    source: str = "USD",
    target: str = "JPY",
    max_delivery_days: int | None = None,
    calc_mode: str = "send",
) -> ComparisonResult:
    return compare_channels(
        amount=Decimal(str(amount)),
        source_currency=source,
        target_currency=target,
        max_delivery_days=max_delivery_days,
        calc_mode=calc_mode,
        channels=CHANNELS,
        rates=RATES,
        currencies=CURRENCIES,
    )


def _eligible_ids(result: ComparisonResult) -> list[str]:
    return [entry.channel.id for entry in result.eligible]


def _eligible_nets(result: ComparisonResult) -> list[str]:
    return [format(entry.quote.net_target, "f") for entry in result.eligible]


def _excluded_map(result: ComparisonResult) -> dict[str, object]:
    return {entry.channel.id: entry for entry in result.excluded}


def test_golden_5000_usd_to_jpy_with_three_day_deadline() -> None:
    result = _compare(max_delivery_days=3)
    assert result.calc_mode == "send"
    assert result.source_currency == "USD" and result.target_currency == "JPY"
    assert result.amount == Decimal("5000.00")
    assert result.amount_currency == "USD"
    assert result.max_delivery_days == 3
    assert result.mid_rate == Decimal("161.7625023413")

    assert _eligible_ids(result) == ["wise", "paypal_xoom"]
    assert _eligible_nets(result) == ["804932", "783765"]
    assert [entry.rank for entry in result.eligible] == [1, 2]
    wise, paypal = result.eligible
    assert wise.quote.tier_rate_percent == Decimal("0.45")
    assert wise.quote.hidden_fx_loss == Decimal("0.00")
    assert wise.quote.total_cost == Decimal("23.99")
    assert paypal.quote.total_cost == Decimal("154.84")

    excluded = _excluded_map(result)
    assert set(excluded) == {"bank_wire", "credit_card"}
    bank_wire = excluded["bank_wire"]
    assert bank_wire.reason_code == REASON_TOO_SLOW
    assert "5 day(s)" in bank_wire.message
    assert "3 day(s)" in bank_wire.message
    assert "2 day(s)" in bank_wire.message
    assert bank_wire.quote.net_target == Decimal("795923")
    assert bank_wire.quote.total_cost == Decimal("79.68")

    card = excluded["credit_card"]
    assert card.reason_code == REASON_DELIVERY_NOT_APPLICABLE
    assert "zero-day card charge" in card.message
    assert card.quote.net_target == Decimal("792697")

    # Wise 804,932 - PayPal/Xoom 783,765 = 21,167 JPY.
    assert result.savings == Decimal("21167")
    assert result.savings_currency == "JPY"
    assert result.savings_note == SAVINGS_NOTE_MULTIPLE


def test_no_deadline_keeps_all_delivery_channels_and_excludes_only_card() -> None:
    result = _compare(max_delivery_days=None)
    assert result.max_delivery_days is None
    assert _eligible_ids(result) == ["wise", "bank_wire", "paypal_xoom"]
    assert _eligible_nets(result) == ["804932", "795923", "783765"]
    excluded = _excluded_map(result)
    assert set(excluded) == {"credit_card"}
    assert excluded["credit_card"].reason_code == REASON_DELIVERY_NOT_APPLICABLE
    assert result.savings == Decimal("21167")


def test_zero_day_deadline_excludes_every_delivery_channel_and_card() -> None:
    result = _compare(max_delivery_days=0)
    assert result.eligible == ()
    excluded = _excluded_map(result)
    assert set(excluded) == {"bank_wire", "wise", "credit_card", "paypal_xoom"}
    assert excluded["bank_wire"].reason_code == REASON_TOO_SLOW
    assert excluded["wise"].reason_code == REASON_TOO_SLOW
    assert excluded["paypal_xoom"].reason_code == REASON_TOO_SLOW
    assert excluded["credit_card"].reason_code == REASON_DELIVERY_NOT_APPLICABLE
    # Gap stated in the message: 5-0, 2-0 and 1-0 days.
    assert "by 5 day(s)" in excluded["bank_wire"].message
    assert "by 2 day(s)" in excluded["wise"].message
    assert "by 1 day(s)" in excluded["paypal_xoom"].message
    assert result.savings is None
    assert result.savings_note == SAVINGS_NOTE_NONE


def test_one_day_deadline_leaves_only_paypal_xoom_with_zero_savings_note() -> None:
    result = _compare(max_delivery_days=1)
    assert _eligible_ids(result) == ["paypal_xoom"]
    assert _eligible_nets(result) == ["783765"]
    excluded = _excluded_map(result)
    assert set(excluded) == {"bank_wire", "wise", "credit_card"}
    assert excluded["bank_wire"].reason_code == REASON_TOO_SLOW
    assert "by 4 day(s)" in excluded["bank_wire"].message
    assert excluded["wise"].reason_code == REASON_TOO_SLOW
    assert "by 1 day(s)" in excluded["wise"].message
    assert excluded["credit_card"].reason_code == REASON_DELIVERY_NOT_APPLICABLE
    assert result.savings == Decimal("0")
    assert result.savings_note == SAVINGS_NOTE_SINGLE


def test_deadline_equal_to_max_days_is_eligible() -> None:
    assert _eligible_ids(_compare(max_delivery_days=2)) == ["wise", "paypal_xoom"]
    assert _eligible_ids(_compare(max_delivery_days=4)) == ["wise", "paypal_xoom"]
    assert _eligible_ids(_compare(max_delivery_days=5)) == [
        "wise",
        "bank_wire",
        "paypal_xoom",
    ]
    # A generous deadline still never admits the zero-day card.
    result = _compare(max_delivery_days=365)
    assert _eligible_ids(result) == ["wise", "bank_wire", "paypal_xoom"]
    assert set(_excluded_map(result)) == {"credit_card"}


def test_receive_mode_comparison_matches_spec_order_and_savings() -> None:
    # All four channels are quoted for the same target amount (100,000 JPY).
    # Eligible nets: paypal_xoom 100,000 and wise 100,000 (tie broken by channel id);
    # bank_wire is too slow at 5 days, credit_card is non-delivery.
    result = _compare(amount=100000, max_delivery_days=3, calc_mode="receive")
    assert result.calc_mode == "receive"
    assert result.amount == Decimal("100000")
    assert result.amount_currency == "JPY"
    assert _eligible_ids(result) == ["paypal_xoom", "wise"]
    assert _eligible_nets(result) == ["100000", "100000"]
    paypal, wise = result.eligible
    assert paypal.quote.amount_source == Decimal("642.30")
    assert wise.quote.amount_source == Decimal("623.73")
    assert paypal.quote.requested_target == Decimal("100000")
    assert wise.quote.requested_target == Decimal("100000")
    excluded = _excluded_map(result)
    assert excluded["bank_wire"].reason_code == REASON_TOO_SLOW
    assert excluded["credit_card"].reason_code == REASON_DELIVERY_NOT_APPLICABLE
    assert result.savings == Decimal("0")
    assert result.savings_currency == "JPY"
    assert result.savings_note == SAVINGS_NOTE_MULTIPLE


def test_receive_mode_with_one_day_deadline_keeps_only_paypal_xoom() -> None:
    result = _compare(amount=100000, max_delivery_days=1, calc_mode="receive")
    assert _eligible_ids(result) == ["paypal_xoom"]
    assert result.eligible[0].quote.amount_source == Decimal("642.30")
    assert set(_excluded_map(result)) == {"bank_wire", "wise", "credit_card"}
    assert result.savings == Decimal("0")
    assert result.savings_note == SAVINGS_NOTE_SINGLE


def test_ordering_savings_and_exclusion_monotonicity_across_deadlines() -> None:
    for source in CODES:
        for target in CODES:
            if source == target:
                continue
            previous_eligible: set[str] | None = None
            for deadline in range(0, 7):
                result = _compare(amount=1000, source=source, target=target, max_delivery_days=deadline)
                nets = [entry.quote.net_target for entry in result.eligible]
                assert nets == sorted(nets, reverse=True)
                eligible_ids = set(_eligible_ids(result))
                if previous_eligible is not None:
                    # Tighter deadline never adds an eligible channel.
                    assert previous_eligible <= eligible_ids
                previous_eligible = eligible_ids

                assert result.savings_currency == target
                if len(nets) >= 2:
                    assert result.savings == nets[0] - nets[-1]
                    assert result.savings_note == SAVINGS_NOTE_MULTIPLE
                elif len(nets) == 1:
                    assert result.savings == 0
                    assert result.savings_note == SAVINGS_NOTE_SINGLE
                else:
                    assert result.savings is None
                    assert result.savings_note == SAVINGS_NOTE_NONE

                # Zero-day non-delivery channel is always excluded.
                excluded_ids = set(_excluded_map(result))
                assert "credit_card" in excluded_ids
                assert "credit_card" not in eligible_ids
                assert len(eligible_ids) + len(excluded_ids) == 4


def test_comparison_is_deterministic() -> None:
    first = _compare(amount=5000, max_delivery_days=3)
    second = _compare(amount=5000, max_delivery_days=3)
    assert first == second
