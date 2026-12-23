"""Offline regression tests over the recorded benchmark fixture (zero tolerance)."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from fx_comparator_mcp.calculator import calculate_send_quote, quantize_minor
from fx_comparator_mcp.datasets import get_channels, get_currencies, get_mid_market_rates

FIXTURE_PATH = (
    Path(__file__).resolve().parent / "fixtures" / "benchmark_usd_jpy_2026-12-23.json"
)
EXPECTED_AMOUNTS = ["100", "1000", "5000", "10000", "25000"]


def _load_fixture() -> dict[str, object]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_fixture_metadata_is_complete_and_well_formed() -> None:
    fixture = _load_fixture()
    assert fixture["fixture_id"] == "benchmark-usd-jpy-2026-12-23"
    recorded_at = datetime.fromisoformat(str(fixture["recorded_at"]))
    assert recorded_at.tzinfo is not None
    reference_date = date.fromisoformat(str(fixture["reference_date"]))
    review_by = date.fromisoformat(str(fixture["review_by"]))
    assert reference_date == date(2026, 12, 23)
    assert reference_date.weekday() in {1, 2, 3}  # Tuesday-Thursday business day
    assert 85 <= (review_by - reference_date).days <= 95
    assert (review_by - reference_date).days == 90
    assert fixture["amounts_usd"] == EXPECTED_AMOUNTS
    assert fixture["pair"] == {"source_currency": "USD", "target_currency": "JPY"}

    ecb = fixture["ecb"]
    assert isinstance(ecb, dict)
    assert ecb["reference_date"] == "2026-12-23"
    assert str(ecb["source_url"]).startswith("https://www.ecb.europa.eu/")
    derived = (Decimal(str(ecb["eur_jpy"])) / Decimal(str(ecb["eur_usd"]))).quantize(
        Decimal("0.0000000001"), rounding=ROUND_HALF_UP
    )
    assert derived == Decimal(str(ecb["usd_jpy_mid"])) == Decimal("161.7625023413")

    wise = fixture["wise_public_quote"]
    assert isinstance(wise, dict)
    assert str(wise["source_url_template"]).startswith("https://wise.com/")
    quotes = wise["quotes"]
    assert isinstance(quotes, list)
    assert [quote["amount_usd"] for quote in quotes] == EXPECTED_AMOUNTS
    assert wise["mid_market_rate"] == "161.92"
    for quote in quotes:
        amount = Decimal(quote["amount_usd"])
        fee = Decimal(quote["fee_usd"])
        rate = Decimal(quote["rate"])
        received = Decimal(quote["received_jpy"])
        assert rate == Decimal("161.92")
        assert fee > 0 and received > 0
        # Public page rounds/truncates to whole yen; allow less than 2 JPY.
        assert abs(received - (amount - fee) * rate) < Decimal("2")
        assert datetime.fromisoformat(quote["date_collected"].replace("Z", "+00:00")).date() == date(
            2026, 12, 23
        )
    assert "not claim" in str(fixture["comparison_note"]).lower() or "does not claim" in str(
        fixture["comparison_note"]
    ).lower()


def test_packaged_mid_market_dataset_matches_recorded_ecb_reference() -> None:
    fixture = _load_fixture()
    ecb = fixture["ecb"]
    assert isinstance(ecb, dict)
    rates = get_mid_market_rates()
    assert rates.as_of.isoformat() == str(ecb["reference_date"])
    assert rates.rates["USD"] == Decimal("1")
    assert rates.rates["JPY"] == Decimal(str(ecb["usd_jpy_mid"]))


def test_offline_five_amount_matrix_matches_recorded_outputs_zero_tolerance() -> None:
    fixture = _load_fixture()
    ecb = fixture["ecb"]
    expected_block = fixture["simulated_expected_outputs"]
    assert isinstance(ecb, dict)
    assert isinstance(expected_block, dict)

    # Feed the recorded ECB mid rate directly into the calculator as an input.
    recorded_rate = Decimal(str(ecb["usd_jpy_mid"]))
    base_rates = get_mid_market_rates()
    rates_with_recorded_input = base_rates.model_copy(
        update={"rates": {**base_rates.rates, "JPY": recorded_rate}}
    )
    currencies = get_currencies()
    wise = get_channels().channel("wise")
    results = expected_block["results"]
    assert isinstance(results, list)
    assert [entry["amount_usd"] for entry in results] == EXPECTED_AMOUNTS

    for recorded in results:
        amount = Decimal(recorded["amount_usd"])
        quote = calculate_send_quote(
            amount=amount,
            source_currency="USD",
            target_currency="JPY",
            channel=wise,
            rates=rates_with_recorded_input,
            currencies=currencies,
        )
        # Zero-tolerance exact Decimal equality against the recorded snapshot.
        assert quote.mid_rate == Decimal(recorded["mid_rate"])
        assert quote.tier_rate_percent == Decimal(recorded["tier_rate_percent"])
        assert quote.fixed_fee == Decimal(recorded["fixed_fee_usd"])
        assert quote.percentage_fee == Decimal(recorded["percentage_fee_usd"])
        assert quote.explicit_fees_total == Decimal(recorded["explicit_fees_total_usd"])
        assert quote.hidden_fx_loss == Decimal(recorded["hidden_fx_loss_usd"])
        assert quote.total_cost == Decimal(recorded["total_cost_usd"])
        assert quote.net_target == Decimal(recorded["net_target_jpy"])
        assert quote.all_in_percentage == Decimal(recorded["all_in_percentage"])
        assert quote.effective_rate == Decimal(recorded["effective_rate"])
        assert quote.mid_rate == recorded_rate
        # Result scale is the JPY minor unit (0 decimals).
        assert quote.net_target == quantize_minor(quote.net_target, 0)


def test_simulated_outputs_differ_from_public_sample_as_documented() -> None:
    fixture = _load_fixture()
    wise = fixture["wise_public_quote"]
    expected_block = fixture["simulated_expected_outputs"]
    assert isinstance(wise, dict)
    assert isinstance(expected_block, dict)
    public_by_amount = {q["amount_usd"]: q for q in wise["quotes"]}
    simulated_by_amount = {r["amount_usd"]: r for r in expected_block["results"]}
    differences = []
    for amount in EXPECTED_AMOUNTS:
        public_net = Decimal(public_by_amount[amount]["received_jpy"])
        simulated_net = Decimal(simulated_by_amount[amount]["net_target_jpy"])
        differences.append(simulated_net - public_net)
    # The simulated channel is intentionally not the live public quote.
    assert any(diff != 0 for diff in differences)
    # Recorded comparison figures used in docs/benchmark.md.
    assert differences == [
        Decimal("46"),
        Decimal("-274"),
        Decimal("-456"),
        Decimal("-1977"),
        Decimal("-1292"),
    ]
