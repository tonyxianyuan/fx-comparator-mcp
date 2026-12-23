# Benchmark fixture, provenance and offline quality gate

This document records how the benchmark snapshot was captured, how to refresh it, what it
does and does not claim, and how the offline CI gate is structured.

## What the benchmark is (and is not)

- **Snapshot-as-oracle**: a dated fixture records inputs (ECB reference mid rate and Wise
  public quote sample) and the exact expected outputs of this server's simulated Wise
  channel for the five-amount matrix `100 / 1,000 / 5,000 / 10,000 / 25,000 USD -> JPY`.
- Offline tests feed the recorded inputs through the calculator and assert the recorded
  expected outputs with **zero tolerance** (`tests/test_benchmark_offline.py`).
- The public Wise sample is a calibration reference captured once on 2026-12-23. This
  project **does not claim real-time equality** between its simulated fees and Wise's live
  pricing, nor does it call any provider at test time. The live drift check is opt-in only.

## Fixture metadata

| Field | Value |
| --- | --- |
| File | `tests/fixtures/benchmark_usd_jpy_2026-12-23.json` |
| `fixture_id` | `benchmark-usd-jpy-2026-12-23` |
| `recorded_at` | `2026-12-24T00:25:22+08:00` (2026-12-23 16:25 UTC) |
| `reference_date` | `2026-12-23` (Wednesday, ordinary ECB business day) |
| `review_by` | `2027-03-23` (90 days after the reference date) |
| Pair | `USD -> JPY` |
| Amounts (USD) | `100`, `1000`, `5000`, `10000`, `25000` |

## Recorded inputs

### ECB reference mid rate

- Source: European Central Bank euro foreign exchange reference rates, daily XML snapshot
  `https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml` (reference page
  `https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html`).
- Reference date: **2026-12-23**.
- Recorded legs: `EUR/USD = 1.0678`, `EUR/JPY = 172.73`.
- Derived USD/JPY mid: `172.73 / 1.0678 = 161.7625023413` (rounded half-up to 10 decimal
  places). The packaged `mid_market_rates.json` uses this same value and date, so the
  fixture and the packaged rate dataset agree.

### Wise public quote sample

- Source: Wise public comparison page, hero comparison table, Wise provider row:
  `https://wise.com/us/compare/?sourceCurrency=USD&targetCurrency=JPY&sendAmount={amount}`.
- Captured on 2026-12-23 (UTC), page mid-market indicator `161.92`.

| Amount USD | Wise fee USD | Wise rate | Wise received JPY | `date_collected` (UTC) |
| --- | --- | --- | --- | --- |
| 100 | 2.52 | 161.92 | 15,784 | 2026-12-23T16:24:41Z |
| 1,000 | 7.26 | 161.92 | 160,744 | 2026-12-23T16:24:47Z |
| 5,000 | 26.01 | 161.92 | 805,388 | 2026-12-23T16:24:19Z |
| 10,000 | 43.96 | 161.92 | 1,612,082 | 2026-12-23T16:24:50Z |
| 25,000 | 97.76 | 161.92 | 4,032,171 | 2026-12-23T16:24:51Z |

## Simulated Wise channel outputs (recorded expected outputs)

Model: `wise` in `channels.json` — 1.50 USD fixed fee, tiers 0.65% / 0.45% / 0.32% on the
post-fixed USD-equivalent (inclusive upper bounds 1,000 / 10,000 USD), 0% FX spread,
1-2 business days. Evaluated with the recorded ECB mid rate `161.7625023413`.

| Amount USD | Tier | Fixed USD | % fee USD | Total cost USD | Net target JPY | All-in % | Effective rate |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 100 | 0.65% | 1.50 | 0.64 | 2.14 | 15,830 | 2.140000 | 158.30000000 |
| 1,000 | 0.65% | 1.50 | 6.49 | 7.99 | 160,470 | 0.799000 | 160.47000000 |
| 5,000 | 0.45% | 1.50 | 22.49 | 23.99 | 804,932 | 0.479800 | 160.98640000 |
| 10,000 | 0.45% | 1.50 | 44.99 | 46.49 | 1,610,105 | 0.464900 | 161.01050000 |
| 25,000 | 0.32% | 1.50 | 80.00 | 81.50 | 4,030,879 | 0.326000 | 161.23516000 |

Hidden FX loss is `0.00` for all five rows (simulated Wise spread is 0%).

## Comparison note: simulated Wise vs public Wise sample

| Amount USD | Simulated net JPY | Public sample net JPY | Difference (sim - public) JPY | Simulated total cost USD | Public fee USD |
| --- | --- | --- | --- | --- | --- |
| 100 | 15,830 | 15,784 | +46 | 2.14 | 2.52 |
| 1,000 | 160,470 | 160,744 | -274 | 7.99 | 7.26 |
| 5,000 | 804,932 | 805,388 | -456 | 23.99 | 26.01 |
| 10,000 | 1,610,105 | 1,612,082 | -1,977 | 46.49 | 43.96 |
| 25,000 | 4,030,879 | 4,032,171 | -1,292 | 81.50 | 97.76 |

Interpretation:

- The two quotes are **not expected to be equal**. The public sample uses Wise's live
  mid-market rate (`161.92`, about 0.10% above the ECB daily reference `161.7625023413`)
  and Wise's own fee structure at capture time; this server's Wise channel is a simplified
  simulation with a 1.50 USD fixed fee and three flat percentage tiers plus zero spread.
- At small amounts the simulated fee can be lower than the observed public fee (e.g. 100
  USD), while at larger amounts the simulated tiers charge differently. The comparison is
  recorded for calibration insight and honesty about the simulation, not as an accuracy
  claim.
- Real-time equality with any provider's live pricing is explicitly **not claimed**. The
  acceptance criterion is reproducibility against the recorded fixture and provenance
  metadata, not matching a moving live quote.

## Recording / refresh procedure

1. **Pick the date.** Use the first ordinary Tuesday-Thursday business day on which the
   fixture is recorded (avoid public holidays). The ECB daily reference rate for that date
   must be published.
2. **Record the ECB mid rate.** Save the daily XML and extract the reference date and the
   `USD` and `JPY` legs:
   ```bash
   curl -sS https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml
   ```
   Compute `USD/JPY = EUR/JPY / EUR/USD` and round half-up to 10 decimal places. Update
   `mid_market_rates.json` only when refreshing the packaged rate dataset as well.
3. **Record the Wise public sample.** For each amount in the matrix fetch the public
   comparison page and read the Wise row of the hero comparison table:
   ```bash
   curl -sS "https://wise.com/us/compare/?sourceCurrency=USD&targetCurrency=JPY&sendAmount=5000"
   ```
   In the page's `__NEXT_DATA__` JSON read
   `props.pageProps.heroV3TableData.comparisonResponse.providers[alias="wise"].quotes[0]`
   for `fee`, `rate`, `receivedAmount` and `dateCollected`. Capture all five amounts
   (100, 1,000, 5,000, 10,000, 25,000) on the same UTC date.
4. **Set provenance metadata.** Record `recorded_at` as an ISO-8601 timestamp with timezone
   offset, `reference_date` as the ECB reference date, and `review_by` about 90 days later
   (the current fixture uses exactly 90 days).
5. **Record expected simulated outputs.** Run the calculator for the five amounts with the
   recorded ECB mid rate and the packaged simulated Wise channel, and write the exact
   decimal strings into `simulated_expected_outputs.results` in the fixture (this is the
   snapshot-as-oracle step; the values are then frozen as regression expectations).
6. **Update this document** (tables above) and the comparison note, including any change in
   the difference column.
7. **Run the offline suite** (`uv run pytest -m "not live" -q`). The offline benchmark tests
   must pass with zero tolerance; live checks remain opt-in.
8. **Review before `review_by`.** After ~90 days, refresh the fixture or record a new dated
   fixture; the live check fails when `review_by` has passed.

## Live drift check (opt-in, never in CI)

`tests/test_live_drift.py` is marked with `@pytest.mark.live` and skipped unless
`RUN_LIVE_BENCHMARK=1`:

```bash
RUN_LIVE_BENCHMARK=1 uv run pytest -m live -q
```

It fetches the current ECB daily XML and the Wise public page and fails if the observed
drift exceeds 5% (ECB) / 10% (Wise public sample) or if `review_by` has passed. Default test
runs skip these tests; CI excludes the `live` marker and runs with `--offline --no-sync`,
so CI never reaches the network.

## Data provenance summary

- **Exchange rates**: ECB euro foreign exchange reference rates, daily snapshot for
  2026-12-23, converted from EUR-based legs to a USD base. The ECB reference rates are a
  public reference benchmark; this learning project is not affiliated with or endorsed by
  the ECB.
- **Channel fees, spreads and delivery times**: manually maintained simulated values for
  learning, stored in `channels.json` with a reference pricing URL and verification date
  per channel. They are not live quotes.
- **Wise public sample**: captured once from a public page for the benchmark comparison
  note only. Wise is a trademark of its owner and is used nominatively; no affiliation or
  endorsement is implied.
- **Disclaimer**: this is an undergraduate fintech coursework project, open source for
  learning and exchange only; nothing here is a quote, financial advice, or an offer to
  exchange currency.

## Offline CI quality gate

`.github/workflows/ci.yml` runs on pushes and pull requests with:

1. `uv lock --check` — the committed `uv.lock` must be current.
2. `uv sync --frozen --python 3.13` — dependencies installed strictly from the lockfile.
3. `uv run --offline --no-sync ruff check .` — lint.
4. `uv run --offline --no-sync mypy` — strict type check of `src/`.
5. `uv run --offline --no-sync pytest -q tests/test_no_float_calculator.py` — explicit
   static no-float gate.
6. `uv run --offline --no-sync pytest -q -m "not live"` — full offline test suite with the
   live drift checks excluded.

## Clean fresh-checkout run

The gate was demonstrated on a fresh clone of commit `0db141f` (phase-7 implementation)
using the committed lockfile and offline commands. The clone contained only committed files
(no `.workbuddy/`, no `.venv/`), then:

| Step | Command | Result |
| --- | --- | --- |
| Lockfile current | `uv lock --check --offline` | Resolved 45 packages in 1ms (current) |
| Frozen install | `uv sync --frozen --offline` | Environment built from committed `uv.lock` and local cache; `resolved 45 packages` |
| Lint | `uv run --offline --no-sync ruff check .` | `All checks passed!` |
| Types | `uv run --offline --no-sync mypy` | `Success: no issues found in 9 source files` |
| Static no-float gate | `uv run --offline --no-sync pytest -q tests/test_no_float_calculator.py` | `3 passed` |
| Offline suite | `uv run --offline --no-sync pytest -q -m "not live"` | `226 passed, 3 deselected` |

The opt-in live drift check was also exercised once manually on 2026-12-23:
`RUN_LIVE_BENCHMARK=1 uv run pytest -m live -q` → `3 passed`; ECB USD/JPY matched the
recorded `161.7625023413` with 0 drift and the live Wise 5,000 USD quote differed from the
recorded public sample by about 0.006%. This check is never part of the default suite or CI.
