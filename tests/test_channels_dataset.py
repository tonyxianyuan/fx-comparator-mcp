"""Tests for the strict channel fee dataset."""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from fx_comparator_mcp.datasets import DATA_DIR, load_channels
from fx_comparator_mcp.models import CHANNEL_IDS, FEE_ORDER, ChannelsDataset


def _raw_channels() -> dict[str, Any]:
    return json.loads((DATA_DIR / "channels.json").read_text(encoding="utf-8"))


def test_packaged_channels_dataset_models_all_four_channels() -> None:
    dataset = load_channels()
    assert {channel.id for channel in dataset.channels} == set(CHANNEL_IDS)
    assert tuple(dataset.fee_order) == FEE_ORDER
    assert dataset.demo_data is True
    for channel in dataset.channels:
        assert isinstance(channel.fixed_fee_usd, Decimal)
        assert isinstance(channel.fx_spread_percent, Decimal)
        assert channel.source_url.startswith("https://")
        assert channel.verified_at.isoformat() == "2026-12-23"
        assert "simulated" in channel.fee_note.lower()
        assert channel.fee_tiers[-1].up_to_usd is None

    bank_wire = dataset.channel("bank_wire")
    assert bank_wire.fixed_fee_usd == Decimal("25.00")
    assert bank_wire.intermediary_fee_usd == Decimal("15.00")
    assert bank_wire.fx_spread_percent == Decimal("0.80")
    assert (bank_wire.delivery_days_min, bank_wire.delivery_days_max) == (2, 5)

    wise = dataset.channel("wise")
    assert wise.fixed_fee_usd == Decimal("1.50")
    assert [tier.rate_percent for tier in wise.fee_tiers] == [
        Decimal("0.65"),
        Decimal("0.45"),
        Decimal("0.32"),
    ]
    assert [tier.up_to_usd for tier in wise.fee_tiers] == [
        Decimal("1000.00"),
        Decimal("10000.00"),
        None,
    ]
    assert wise.fx_spread_percent == Decimal("0.00")
    assert (wise.delivery_days_min, wise.delivery_days_max) == (1, 2)

    card = dataset.channel("credit_card")
    assert card.category == "card_non_delivery"
    assert card.delivery_days_max == 0
    assert card.fee_tiers[0].rate_percent == Decimal("1.50")
    assert card.fx_spread_percent == Decimal("0.50")

    paypal = dataset.channel("paypal_xoom")
    assert paypal.fixed_fee_usd == Decimal("4.99")
    assert paypal.fx_spread_percent == Decimal("3.00")
    assert (paypal.delivery_days_min, paypal.delivery_days_max) == (0, 1)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.__setitem__("fee_order", ["fixed_fee", "fx_conversion"]),
        lambda d: d["channels"].pop(),
        lambda d: d["channels"][0].__setitem__("id", "bank_wire "),
        lambda d: d["channels"][0].__setitem__("fixed_fee_usd", "25.00%"),
        lambda d: d["channels"][0].__setitem__("fixed_fee_usd", 25.0),
        lambda d: d["channels"][0].__setitem__("fixed_fee_usd", "-1.00"),
        lambda d: d["channels"][0].__setitem__("fx_spread_percent", "100.00"),
        lambda d: d["channels"][0].__setitem__("category", "card_non_delivery"),
        lambda d: d["channels"][1].__setitem__("delivery_days_max", 0),
        lambda d: d["channels"][1]["fee_tiers"].__setitem__(
            2, {"up_to_usd": "50000.00", "rate_percent": "0.32"}
        ),
        lambda d: d["channels"][1]["fee_tiers"].__setitem__(
            1, {"up_to_usd": "500.00", "rate_percent": "0.45"}
        ),
        lambda d: d["channels"][1]["fee_tiers"].__setitem__(
            0, {"up_to_usd": None, "rate_percent": "0.65"}
        ),
        lambda d: d["channels"][1]["fee_tiers"][0].update({"rate_percent": "101.00"}),
        lambda d: d["channels"][2].__setitem__("delivery_days_max", 1),
        lambda d: d["channels"][0].pop("source_url"),
        lambda d: d["channels"][0].pop("verified_at"),
        lambda d: d["channels"][0].pop("fee_note"),
        lambda d: d.__setitem__("demo_data", "yes"),
    ],
    ids=[
        "wrong-fee-order",
        "missing-channel",
        "invalid-channel-id",
        "percent-sign-fee",
        "float-fee",
        "negative-fee",
        "spread-at-100",
        "card-category-with-days",
        "delivery-channel-zero-days",
        "last-tier-not-open",
        "tiers-not-increasing",
        "open-tier-in-middle",
        "rate-over-100",
        "card-channel-with-days",
        "missing-source-url",
        "missing-verified-at",
        "missing-fee-note",
        "non-bool-demo-flag",
    ],
)
def test_malformed_channel_records_are_rejected(mutation: Any) -> None:
    raw = copy.deepcopy(_raw_channels())
    mutation(raw)
    with pytest.raises(ValidationError):
        ChannelsDataset.model_validate(raw)
