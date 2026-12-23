"""Opt-in live drift checks for the benchmark fixture.

These tests are marked ``live`` and skipped unless ``RUN_LIVE_BENCHMARK=1`` is set.
CI never sets that variable and excludes the ``live`` marker, so CI never touches the
network. Run them manually with:

    RUN_LIVE_BENCHMARK=1 uv run pytest -m live -q
"""

from __future__ import annotations

import json
import os
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RUN_LIVE_BENCHMARK") != "1",
        reason="live benchmark drift check is opt-in; set RUN_LIVE_BENCHMARK=1",
    ),
]

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "benchmark_usd_jpy_2026-12-23.json"
ECB_XML_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
LIVE_DRIFT_TOLERANCE = Decimal("0.05")


def _fixture() -> dict[str, Any]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _fetch_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "fx-comparator-mcp-live-check"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return str(response.read().decode("utf-8"))


def test_live_ecb_reference_rate_drift_is_within_tolerance() -> None:
    fixture = _fixture()
    ecb = fixture["ecb"]
    recorded = Decimal(ecb["usd_jpy_mid"])
    xml_text = _fetch_text(ECB_XML_URL)
    root = ET.fromstring(xml_text)
    rates: dict[str, Decimal] = {}
    live_date = ""
    for element in root.iter():
        if element.tag.endswith("Cube") and element.attrib.get("time"):
            live_date = element.attrib["time"]
        if element.tag.endswith("Cube") and "currency" in element.attrib and "rate" in element.attrib:
            rates[element.attrib["currency"]] = Decimal(element.attrib["rate"])
    assert {"USD", "JPY"} <= set(rates)
    live_mid = (rates["JPY"] / rates["USD"]).quantize(
        Decimal("0.0000000001"), rounding=ROUND_HALF_UP
    )
    drift = abs(live_mid - recorded) / recorded
    print(f"ECB live date={live_date} live USD/JPY={live_mid} recorded={recorded} drift={drift}")
    assert drift <= LIVE_DRIFT_TOLERANCE, (
        f"ECB USD/JPY drifted {drift:.2%} from recorded benchmark rate"
    )


def test_live_wise_public_quote_matches_recorded_shape() -> None:
    fixture = _fixture()
    recorded_quote = next(
        q for q in fixture["wise_public_quote"]["quotes"] if q["amount_usd"] == "5000"
    )
    url = fixture["wise_public_quote"]["source_url_template"].format(amount="5000")
    html = _fetch_text(url)
    marker = '<script id="__NEXT_DATA__" type="application/json">'
    start = html.index(marker) + len(marker)
    end = html.index("</script>", start)
    data = json.loads(html[start:end])
    comparison = data["props"]["pageProps"]["heroV3TableData"]["comparisonResponse"]
    wise_provider = next(p for p in comparison["providers"] if p.get("alias") == "wise")
    live_quote = wise_provider["quotes"][0]
    live_received = Decimal(str(live_quote["receivedAmount"]))
    recorded_received = Decimal(str(recorded_quote["received_jpy"]))
    drift = abs(live_received - recorded_received) / recorded_received
    print(
        f"Wise live fee={live_quote['fee']} rate={live_quote['rate']} received={live_received} "
        f"recorded_received={recorded_received} drift={drift}"
    )
    assert Decimal(str(live_quote["rate"])) > 0
    assert drift <= Decimal("0.10"), f"Wise USD->JPY quote drifted {drift:.2%}"


def test_fixture_review_date_has_not_passed() -> None:
    fixture = _fixture()
    review_by = date.fromisoformat(fixture["review_by"])
    today = datetime.now(UTC).date()
    assert today <= review_by, (
        f"benchmark fixture review_by {review_by} has passed; refresh the fixture per docs/benchmark.md"
    )
