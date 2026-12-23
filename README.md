# fx-comparator-mcp

A read-only, stateless MCP (Model Context Protocol) server for comparing the real cost of
cross-border money transfers: mid-market FX conversion, fixed fees, intermediary fees,
tiered percentage fees and hidden FX spreads across four modelled channels.

The LLM only extracts intent from natural language (amount, source currency, target
currency, maximum acceptable delivery days); every number is computed deterministically in
Python with `decimal.Decimal` (no floats). The server is built on `mcp>=2.4` (`MCPServer`),
Python >= 3.11, `pydantic` and `pytest`, managed with [`uv`](https://docs.astral.sh/uv/).

> **Disclaimer**
>
> This is an undergraduate fintech coursework project, open source for learning and
> exchange only. It is **not** a quote, financial advice, or an offer to exchange currency.
> Exchange rates are **dated public reference values** (an ECB daily reference snapshot);
> channel fees, spreads and delivery times are **manually maintained simulated values** for
> learning and may differ from real pricing. Channel names and trademarks belong to their
> respective owners and are used **nominatively** for comparison only; no affiliation or
> endorsement is implied. Where a public provider sample is shown for benchmark comparison,
> real-time equality with that provider's live pricing is **not claimed**. Use at your own
> risk; verify any real transfer with the provider before sending money.

The full specification lives in the repository's GitHub issue tracker (labels
`ready-for-agent`), with the implementation contract pinned in [`docs/spec.md`](docs/spec.md).

## Requirements

- Python 3.11 or newer (developed and locked on Python 3.13)
- [`uv`](https://docs.astral.sh/uv/)

## Installation and running

```bash
uv sync --frozen
```

Run the server over stdio:

```bash
uv run fx-comparator-mcp
```

The server is read-only and stateless: it ships three JSON datasets (currencies, dated
mid-market rates, channel fee structures) and never performs network calls, file writes or
payment actions.

## MCP Inspector

Launch the server in MCP Inspector (requires Node.js / `npx`):

```bash
uv sync --frozen
npx @modelcontextprotocol/inspector .venv/Scripts/fx-comparator-mcp.exe
```

On macOS or Linux use `.venv/bin/fx-comparator-mcp` instead. A headless check uses
Inspector's CLI mode:

```bash
npx @modelcontextprotocol/inspector --cli .venv/Scripts/fx-comparator-mcp.exe --method tools/list
npx @modelcontextprotocol/inspector --cli .venv/Scripts/fx-comparator-mcp.exe --method resources/list
```

## MCP host configuration (`mcpServers`)

Ready-to-paste configuration for an MCP-capable Agent host. Replace
`/absolute/path/to/fx-comparator-mcp` with the absolute path of your checkout (use forward
slashes, or escaped backslashes on Windows) and run `uv sync --frozen` once first:

```json
{
  "mcpServers": {
    "fx-comparator": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/absolute/path/to/fx-comparator-mcp",
        "fx-comparator-mcp"
      ]
    }
  }
}
```

Alternatively point the host directly at the installed console script
(`.venv/bin/fx-comparator-mcp` on macOS/Linux or `.venv\Scripts\fx-comparator-mcp.exe` on
Windows) with an empty `args` array.

### Agent-side rules

1. Extract only intent from the user (amount, source currency, target currency, optional
   maximum delivery days, optional send/receive mode). Never compute rates, fees or
   spreads mentally; call the tools and report their output.
2. Call `compare_transfer_channels` for multi-channel questions and
   `calculate_channel_detail` for a single-channel breakdown or follow-up.
3. If a tool returns `status: "validation_error"`, follow `retry_instruction`:
   - `action: "retry"` means a deterministic repair exists in `corrected_call`; apply it
     **once**.
   - `action: "ask_user"` means the value depends on the user (ambiguous symbol, unknown
     channel, invalid amount, same currency, unsupported mode). Never guess ambiguous
     symbols such as `¥` or `$`; ask using `clarification_question` / `valid_options`, or
     use the matching entry in `alternative_calls` once the user chooses.
   - If the single retry **also** returns `validation_error`, stop retrying and escalate to
     the user with the option list instead of looping.
4. Relay the provenance fields (`as_of`, `source`, `demo_data`, `disclaimer`) and mention
   that fees are simulated and rates are dated reference values.

## Tools

### `compare_transfer_channels`

Compares all four modelled channels for an amount between two currencies and optionally
against a delivery deadline.

| Parameter | Type | Required | Description |
| --- | --- | --- | --- |
| `amount` | JSON number or decimal string | yes | Amount in the source currency (`send` mode) or the target currency (`receive` mode). Validated at the entry boundary into `Decimal`. |
| `source_currency` | plain string | yes | ISO code, Chinese name/alias or unambiguous symbol (e.g. `USD`, `美元`, `美金`, `US$`). |
| `target_currency` | plain string | yes | Same accepted forms; must differ from the source currency. |
| `max_delivery_days` | integer or null, optional | no | Maximum acceptable delivery days in `[0, 365]`; omit or `null` for no deadline. |
| `calc_mode` | plain string, default `"send"` | no | `"send"` (what lands for a given amount sent) or `"receive"` (what must be sent so the recipient gets the amount). |

Response (`status: "ok"`):

- `calc_mode`, `source_currency`, `target_currency`, `amount`, `amount_currency`,
  `max_delivery_days`, `mid_rate`
- `eligible`: channels that can deliver within the deadline, sorted by `net_target`
  descending (ties by channel id ascending), each with `rank`, `channel_id`, `channel_name`,
  `channel_category`, `delivery_days_min`, `delivery_days_max`, `amount_source`, `net_target`
  (and `requested_target` in receive mode), and `breakdown`
- `excluded`: every non-eligible channel with a `reason_code` and human `message`:
  - `DELIVERY_NOT_APPLICABLE` — the zero-day credit card is always excluded from arrival
    comparison (even with no deadline or `max_delivery_days: 0`), but remains listed in
    `list_supported_options`
  - `TOO_SLOW` — the channel's maximum delivery days exceed the requested maximum; the
    message states the exceeded gap in days
- `savings` (best eligible net minus worst eligible net, in `savings_currency`),
  `savings_note`; savings are `"0"` with a note when only one channel is eligible and
  `null` with a note when none is eligible
- provenance: `as_of`, `source`, `source_url`, `demo_data`, `fees_simulated`, `fees_note`,
  `disclaimer`

Example — 5,000 USD to JPY with `max_delivery_days = 3` (send mode):

| Rank / status | Channel | Net target | Key detail |
| --- | --- | --- | --- |
| Eligible #1 | `wise` | 804,932 JPY | second tier 0.45%, 0% spread, total cost 23.99 USD |
| Eligible #2 | `paypal_xoom` | 783,765 JPY | 4.99 USD fixed, 3% spread, total cost 154.84 USD |
| Excluded `TOO_SLOW` | `bank_wire` | — | 5-day maximum exceeds 3 days by 2 days |
| Excluded `DELIVERY_NOT_APPLICABLE` | `credit_card` | — | zero-day card charge, not a delivery channel |
| Savings | | 21,167 JPY | best 804,932 − worst 783,765 |

### `calculate_channel_detail`

Returns the complete cost breakdown for one channel.

| Parameter | Type | Required | Description |
| --- | --- | --- | --- |
| `amount` | JSON number or decimal string | yes | Amount in the source currency (`send`) or target currency (`receive`). |
| `source_currency` | plain string | yes | ISO code, Chinese name/alias or unambiguous symbol. |
| `target_currency` | plain string | yes | Same accepted forms; must differ from source. |
| `channel_id` | plain string | yes | `bank_wire`, `wise`, `credit_card` or `paypal_xoom`. |
| `calc_mode` | plain string, default `"send"` | no | `"send"` or `"receive"`. |

Response (`status: "ok"`) fields:

- `status`, `calc_mode`, `channel` (`id`, `display_name`, `category`),
  `source_currency`, `target_currency`, `amount_source`, `net_target`, `mid_rate`
- `requested_target` (receive mode only)
- `breakdown` (all money fields are in the source currency unless stated):
  `fixed_fee`, `intermediary_fee`, `percentage_fee`, `tier_rate_percent`,
  `explicit_fees_total`, `residual_principal`, `fx_spread_percent`, `hidden_fx_loss`,
  `total_cost`, `all_in_percentage` (percentage points), `effective_rate` (target units per
  source unit, 8 dp)
- provenance: `as_of`, `source`, `source_url`, `demo_data`, `fees_simulated`, `fees_note`,
  `disclaimer`

Fee order (see [`docs/spec.md`](docs/spec.md)): fixed fee, intermediary fee converted to
the source currency at mid, tiered percentage fee on the post-fixed USD-equivalent
(inclusive tier thresholds), then conversion at `mid_rate * (1 - spread)`. All arithmetic
is `Decimal` with `ROUND_HALF_UP`; the calculator contains no float arithmetic (enforced by
a static AST test).

### `list_supported_options`

Takes no arguments. Returns the six supported currencies (code, Chinese name, symbols,
minor unit, aliases), the ambiguous-symbol table (`¥` -> JPY/CNY, `$` -> USD/HKD), the
available channels, plus `as_of`, `source`, `source_url`, `demo_data` and the disclaimer.
Use it when the user needs to choose between options.

## Resources

| URI | Contents |
| --- | --- |
| `fx://currencies` | Currency metadata for USD, JPY, CNY, EUR, GBP, HKD: Chinese name, unambiguous symbols, minor unit, aliases, ambiguous-symbol table, `as_of`, `verification_date`, `source`, `demo_data`, `disclaimer`. |
| `fx://rates/mid-market` | USD-anchored mid-market reference rates as decimal strings, `base_currency`, `as_of`, `verification_date`, `source`, `source_url`, `derivation`, `demo_data`, `disclaimer`. |
| `fx://channels` | Four channel fee structures with `fee_order`, `rounding_rule`, `tier_basis`, per-channel fixed/intermediary fees, tier thresholds and rates, FX spread, delivery day range, category, `source_url`, `verified_at`, simulated-fee note, `as_of`, `demo_data`, `disclaimer`. |

## Validation error contract

Every tool returns either `status: "ok"` or a structured `status: "validation_error"`
envelope (returned, never raised as an MCP error for business validation):

```json
{
  "status": "validation_error",
  "error_code": "AMBIGUOUS_CURRENCY",
  "field": "target_currency",
  "received": "¥",
  "message": "...",
  "valid_options": [
    {"code": "JPY", "chinese_name": "日元", "symbols": ["JP¥", "円"], "minor_unit": "0", "aliases": ["日圆", "Japanese yen", "yen"]},
    {"code": "CNY", "chinese_name": "人民币", "symbols": ["CN¥", "元"], "minor_unit": "2", "aliases": ["RMB", "CN-yen", "Chinese yuan", "yuan"]}
  ],
  "retry_instruction": {
    "action": "ask_user",
    "message": "... if a retry also returns validation_error, stop retrying and ask the user ...",
    "corrected_call": null,
    "alternative_calls": [
      {"tool": "compare_transfer_channels", "arguments": {"amount": 5000, "source_currency": "USD", "target_currency": "JPY", "max_delivery_days": 3, "calc_mode": "send"}},
      {"tool": "compare_transfer_channels", "arguments": {"amount": 5000, "source_currency": "USD", "target_currency": "CNY", "max_delivery_days": 3, "calc_mode": "send"}}
    ],
    "clarification_question": "Which currency did you mean by '¥': JPY (日元), CNY (人民币)?"
  }
}
```

- Closed error-code enum: `INVALID_CURRENCY`, `AMBIGUOUS_CURRENCY`, `INVALID_CHANNEL`,
  `INVALID_AMOUNT`, `SAME_CURRENCY`, `INVALID_CALC_MODE`, `INVALID_DELIVERY_DAYS`.
- **Currency recognition**: strict uppercase three-letter codes, Chinese names, curated
  aliases and unambiguous symbols (`美元`, `美金`, `日元`, `港币`, `欧元`, `英镑`, `RMB`,
  `US$`, `HK$`, `CN¥`, `CN-yen`, `JP¥`, `円`, `€`, `£`, `元`, ...) are accepted.
  Ambiguous symbols (`¥`, `￥`, `$`) are **never guessed**; lowercase codes such as `usd`
  return `INVALID_CURRENCY` with a deterministic `corrected_call` (`USD`).
- **Channel recognition**: unknown ids such as `alipay` return all four supported channels;
  case mismatches get a deterministic `corrected_call`.
- **Amounts**: JSON numbers or decimal strings are converted through their string form into
  `Decimal`. Booleans, `null`, lists/objects, NaN/Infinity, zero, negatives, malformed
  strings (symbols, commas, exponents), values above `1000000000` and over-precise amounts
  (e.g. `100.5` JPY) return `INVALID_AMOUNT` with an `ask_user` instruction.
- The `amount` tool parameter is intentionally typed as `Any` so booleans/nulls/collections
  reach the validator raw instead of being coerced; currencies, channel and `calc_mode` are
  plain strings (never enums/literals). Structural schema errors (missing required
  arguments, non-string values for string parameters) are framework-level errors — see
  [`docs/decisions/probe-mcp-argument-validation.md`](docs/decisions/probe-mcp-argument-validation.md).

## Offline demo

One command runs the deterministic end-to-end demo against the real server in memory:

```bash
uv run python scripts/demo.py
```

It plays a scripted stub agent through both canonical flows and fails non-zero if any tool
output drifts:

1. Compare 5,000 USD to JPY with a 3-day deadline (eligible/excluded channels, zero-day
   credit-card exclusion, savings 21,167 JPY), then a Wise detail follow-up matching the
   comparison breakdown.
2. An invalid first attempt using the Chinese alias `美金` and the ambiguous symbol `¥`
   returns `AMBIGUOUS_CURRENCY` with candidates `JPY`/`CNY`; after the user chooses `JPY`,
   the corrected call succeeds. A second scenario shows a second failure after one retry
   escalating to the user with valid options instead of looping.

A manual Agent-host checklist covering the same flows is in
[`docs/agent-host-checklist.md`](docs/agent-host-checklist.md), with its walkthrough result
noted there.

## Data provenance and benchmark

- **Currencies**: ISO 4217 codes with curated Chinese names, aliases, unambiguous symbols,
  minor units and an explicit ambiguous-symbol table.
- **Mid-market rates**: ECB euro foreign exchange reference rates for **2026-12-23**,
  converted to a USD base (`USD/JPY = 172.73 / 1.0678 = 161.7625023413`). These are dated
  public reference values, not live quotes.
- **Channel fees**: simulated, manually maintained values in `channels.json` (bank wire
  25 USD fixed + 15 USD intermediary + 0.8% spread, 2-5 days; Wise 1.50 USD fixed +
  0.65%/0.45%/0.32% tiers + 0% spread, 1-2 days; credit card 1.5% fee + 0.5% spread, 0 days,
  non-delivery; PayPal/Xoom 4.99 USD fixed + 3.0% spread, 0-1 day). Each channel carries a
  reference pricing URL, verification date and simulated-fee note. Read the full fee order,
  rounding and receive-mode inversion rules in [`docs/spec.md`](docs/spec.md).
- **Benchmark fixture**: `tests/fixtures/benchmark_usd_jpy_2026-12-23.json` records the ECB
  mid rate and a Wise public quote sample for 100 / 1,000 / 5,000 / 10,000 / 25,000 USD to
  JPY, with `recorded_at`, `source_url`, `reference_date` 2026-12-23 and `review_by`
  2027-03-23. Offline tests assert the recorded simulated outputs with zero tolerance. The
  simulated Wise quotes differ from the public sample (differences +46, −274, −456, −1,977,
  −1,292 JPY across the matrix) because the simulation uses a different dated mid rate and
  simplified fee tiers; **real-time equality with Wise pricing is not claimed**. See
  [`docs/benchmark.md`](docs/benchmark.md) for the comparison note, provenance, refresh
  procedure and CI gate.
- **Decision notes**: [`docs/decisions/spike-send-rounding.md`](docs/decisions/spike-send-rounding.md),
  [`docs/decisions/spike-receive-inversion.md`](docs/decisions/spike-receive-inversion.md)
  (records why receive-mode overshoot is bounded by the source minor step and can jump at
  Wise tier boundaries), and
  [`docs/decisions/probe-mcp-argument-validation.md`](docs/decisions/probe-mcp-argument-validation.md).

## Development

```bash
uv run pytest -q                     # all tests; live checks are skipped by default
uv run pytest -q -m "not live"       # offline suite only (what CI runs)
uv run ruff check .
uv run mypy
uv run pytest -q tests/test_no_float_calculator.py   # static no-float gate
uv lock --check                      # committed lockfile must be current
```

Opt-in live drift checks (never run in CI; set the environment variable explicitly):

```bash
RUN_LIVE_BENCHMARK=1 uv run pytest -m live -q
```

CI (`.github/workflows/ci.yml`) runs `uv lock --check`, `uv sync --frozen`, lint, type check,
the static no-float check and the offline test suite with `--offline --no-sync` and
`-m "not live"`. A clean fresh-checkout run is recorded in `docs/benchmark.md`.

Project layout:

```
src/fx_comparator_mcp/
  data/          currencies.json, mid_market_rates.json, channels.json
  models.py      strict Pydantic models (Decimal only, no floats)
  datasets.py    offline dataset loaders
  calculator.py  pure Decimal send/receive calculator (no I/O, no framework imports)
  comparison.py  pure deadline-aware channel comparison
  validation.py  stateless self-healing validation and error envelopes
  payloads.py    JSON serialisation of datasets, quotes and comparisons
  server.py      MCPServer resources and tools
tests/           offline unit, protocol, benchmark and demo tests (+ fixtures/)
scripts/         spikes/ probes and the end-to-end demo
docs/            spec.md, benchmark.md, decisions/, agent-host-checklist.md
```
