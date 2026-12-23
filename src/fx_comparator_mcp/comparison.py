"""Pure multi-channel comparison against an optional delivery deadline.

No I/O and no framework imports. Uses the same calculator quotes and the same normative
eligibility rules as docs/spec.md section 4.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from fx_comparator_mcp.calculator import (
    ChannelQuote,
    calculate_receive_quote,
    calculate_send_quote,
    compute_mid_rate,
    quantize_minor,
)
from fx_comparator_mcp.models import (
    ChannelRecord,
    ChannelsDataset,
    CurrenciesDataset,
    MidMarketRates,
)

REASON_DELIVERY_NOT_APPLICABLE = "DELIVERY_NOT_APPLICABLE"
REASON_TOO_SLOW = "TOO_SLOW"

SAVINGS_NOTE_MULTIPLE = (
    "Best eligible net target minus worst eligible net target, in the target currency."
)
SAVINGS_NOTE_SINGLE = "Only one channel is eligible; savings are defined as zero."
SAVINGS_NOTE_NONE = "No channel is eligible for the requested deadline; savings are undefined."


@dataclass(frozen=True)
class EligibleChannel:
    rank: int
    channel: ChannelRecord
    quote: ChannelQuote


@dataclass(frozen=True)
class ExcludedChannel:
    channel: ChannelRecord
    quote: ChannelQuote
    reason_code: str
    message: str


@dataclass(frozen=True)
class ComparisonResult:
    calc_mode: str
    source_currency: str
    target_currency: str
    amount: Decimal
    amount_currency: str
    max_delivery_days: int | None
    mid_rate: Decimal
    eligible: tuple[EligibleChannel, ...]
    excluded: tuple[ExcludedChannel, ...]
    savings: Decimal | None
    savings_currency: str
    savings_note: str


def _too_slow_message(channel: ChannelRecord, max_delivery_days: int) -> str:
    gap = channel.delivery_days_max - max_delivery_days
    return (
        f"{channel.display_name} can take up to {channel.delivery_days_max} day(s), which "
        f"exceeds the requested maximum of {max_delivery_days} day(s) by {gap} day(s)."
    )


def _delivery_not_applicable_message(channel: ChannelRecord) -> str:
    return (
        f"{channel.display_name} is a zero-day card charge (category {channel.category}), "
        "not a transfer arrival channel, so it is always excluded from arrival comparison."
    )


def compare_channels(
    amount: Decimal,
    source_currency: str,
    target_currency: str,
    max_delivery_days: int | None,
    calc_mode: str,
    channels: ChannelsDataset,
    rates: MidMarketRates,
    currencies: CurrenciesDataset,
) -> ComparisonResult:
    """Compute every channel quote and classify it as eligible or excluded."""

    if calc_mode not in {"send", "receive"}:
        raise ValueError(f"unsupported calc_mode {calc_mode!r}")

    relevant_minor = currencies.currency(
        source_currency if calc_mode == "send" else target_currency
    ).minor_unit
    amount_quantized = quantize_minor(amount, relevant_minor)
    mid_rate = compute_mid_rate(rates, source_currency, target_currency)

    eligible_pairs: list[tuple[ChannelRecord, ChannelQuote]] = []
    excluded_entries: list[ExcludedChannel] = []

    for channel in channels.channels:
        if calc_mode == "receive":
            quote = calculate_receive_quote(
                target=amount_quantized,
                source_currency=source_currency,
                target_currency=target_currency,
                channel=channel,
                rates=rates,
                currencies=currencies,
            )
        else:
            quote = calculate_send_quote(
                amount=amount_quantized,
                source_currency=source_currency,
                target_currency=target_currency,
                channel=channel,
                rates=rates,
                currencies=currencies,
            )

        if channel.category == "card_non_delivery":
            excluded_entries.append(
                ExcludedChannel(
                    channel=channel,
                    quote=quote,
                    reason_code=REASON_DELIVERY_NOT_APPLICABLE,
                    message=_delivery_not_applicable_message(channel),
                )
            )
            continue
        if max_delivery_days is not None and channel.delivery_days_max > max_delivery_days:
            excluded_entries.append(
                ExcludedChannel(
                    channel=channel,
                    quote=quote,
                    reason_code=REASON_TOO_SLOW,
                    message=_too_slow_message(channel, max_delivery_days),
                )
            )
            continue
        eligible_pairs.append((channel, quote))

    # Highest net target first; ties broken by channel id ascending for determinism.
    eligible_pairs.sort(key=lambda pair: (-pair[1].net_target, pair[0].id))
    eligible = tuple(
        EligibleChannel(rank=index + 1, channel=channel, quote=quote)
        for index, (channel, quote) in enumerate(eligible_pairs)
    )

    target_minor = currencies.currency(target_currency).minor_unit
    savings_currency = target_currency
    if len(eligible) >= 2:
        best_net = eligible[0].quote.net_target
        worst_net = eligible[-1].quote.net_target
        savings: Decimal | None = quantize_minor(best_net - worst_net, target_minor)
        savings_note = SAVINGS_NOTE_MULTIPLE
    elif len(eligible) == 1:
        savings = quantize_minor(Decimal(0), target_minor)
        savings_note = SAVINGS_NOTE_SINGLE
    else:
        savings = None
        savings_note = SAVINGS_NOTE_NONE

    return ComparisonResult(
        calc_mode=calc_mode,
        source_currency=source_currency,
        target_currency=target_currency,
        amount=amount_quantized,
        amount_currency=source_currency if calc_mode == "send" else target_currency,
        max_delivery_days=max_delivery_days,
        mid_rate=mid_rate,
        eligible=eligible,
        excluded=tuple(excluded_entries),
        savings=savings,
        savings_currency=savings_currency,
        savings_note=savings_note,
    )
