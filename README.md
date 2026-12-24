# fx-comparator-mcp

<p align="center">
  <strong>English</strong> | <a href="README-ch-CN.md">简体中文</a>
</p>

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](#quickstart--mcp-client-integration)
[![uv](https://img.shields.io/badge/managed%20with-uv-DE5FE9)](https://docs.astral.sh/uv/)
[![MCP](https://img.shields.io/badge/MCP-mcp%20%3E%3D%202.4.1-6E56CF)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Tests: offline deterministic](https://img.shields.io/badge/tests-offline%20deterministic-brightgreen)](docs/benchmark.md)

A read-only, stateless **Model Context Protocol (MCP)** server for comparing the true cost of
cross-border money transfers. It enforces a clean boundary between **LLM semantic parsing** and
**deterministic `decimal.Decimal` financial arithmetic**: the model only extracts user intent
(amount, currencies, deadline, calculation mode), while pure Python computes every rate, fee,
FX spread, and net payout.

> [!NOTE]
> **Educational project — not a live quote.** This is an undergraduate fintech coursework
> project built on dated public reference rates and **simulated** channel fees. It does not
> provide financial, FX, tax, or legal advice, and produces no live executable quotes. Please
> read the [full disclaimer](#disclaimer) before relying on any output.

## Why This Project Exists

**LLMs excel at intent, not FX arithmetic.** Asking a model to compute exchange rates, tiered
fees, and spreads in its head produces unauditable, inconsistent, and irreproducible numbers.
In this architecture, the LLM interprets natural language and invokes a tool; all money math
runs deterministically in pure Python using `Decimal` and `ROUND_HALF_UP`.

**Raw exceptions break agent recovery.** Raising an unhandled exception on a lowercase currency
code or an ambiguous `¥` symbol forces the calling agent to guess. Instead, every business
validation failure returns a structured, stateless `validation_error` envelope that either
provides a single deterministic corrected call or instructs the agent to ask the user.

```mermaid
flowchart LR
    U["User natural language"] --> A["LLM agent: extract intent only"]
    A --> T["MCP tool call<br/>plain string params, amount: Any"]
    T --> V{"Stateless validator"}
    V -- "invalid" --> E["validation_error envelope<br/>error_code, field, received,<br/>valid_options, retry_instruction"]
    E -- "action: retry (once)" --> T
    E -- "action: ask_user" --> A
    V -- "valid" --> C["Pure Decimal calculator<br/>send quote or receive inversion"]
    C --> D["Deterministic breakdown<br/>+ comparison + provenance + disclaimer"]
    D --> A
```

### Key Engineering Guarantees

- **Zero binary floats in the calculator.** `calculator.py` performs all arithmetic with
  `Decimal` under `ROUND_HALF_UP`. An AST test (`tests/test_no_float_calculator.py`) statically
  forbids float literals, `float()` calls, float division, and non-pure imports.
- **Stateless and read-only.** No network calls, no file writes, and no payment execution. All
  tools declare `read_only_hint=True`, `destructive_hint=False`, `idempotent_hint=True`, and
  `open_world_hint=False`.
- **Deterministic offline CI.** The default test suite runs completely offline; live rate drift
  checks are strictly opt-in and skipped in CI.
- **Reproducible outputs.** Every monetary value is serialized as a plain decimal string (never
  a JSON float), and the reported 10-decimal mid rate is the exact rate used in that quote's
  calculation.

## Features & Explicit Scope

- **6 supported currencies**: `USD`, `JPY`, `CNY`, `EUR`, `GBP`, `HKD`.
- **4 modelled channels**: `bank_wire`, `wise`, `credit_card`, and `paypal_xoom`.
- **Dual calculation modes**: `calc_mode="send"` (default) calculates what lands for a given
  source amount; `calc_mode="receive"` solves for the minimum source amount required to deliver
  a target payout.
- **Deadline-aware comparison**: an optional `max_delivery_days` integer in `[0, 365]` filters
  eligible channels and returns explicit exclusion reasons.
- **Zero-day channel exclusion**: `credit_card` (`card_non_delivery`, 0 days) is never eligible
  in arrival-time comparisons — even with no deadline or `max_delivery_days: 0` — and is always
  reported under `excluded` with `DELIVERY_NOT_APPLICABLE`. It remains visible in
  `list_supported_options` and usable in `calculate_channel_detail`.
- **Explicit vs. hidden cost breakdown**: FX spread losses are reported separately alongside
  fixed, intermediary, and percentage fees.

### Supported Currencies

| Code | Chinese name | Unambiguous symbols | Minor unit | Aliases |
| --- | --- | --- | --- | --- |
| `USD` | 美元 | `US$` | 2 | `美金`, `US dollar`, `US-dollar` |
| `JPY` | 日元 | `JP¥`, `円` | 0 | `日圆`, `Japanese yen`, `yen` |
| `CNY` | 人民币 | `CN¥`, `元` | 2 | `RMB`, `CN-yen`, `Chinese yuan`, `yuan` |
| `EUR` | 欧元 | `€` | 2 | `euro` |
| `GBP` | 英镑 | `£` | 2 | `British pound`, `pound sterling` |
| `HKD` | 港币 | `HK$` | 2 | `港元`, `Hong Kong dollar`, `HK dollar` |

Ambiguous symbols are intentionally **not** auto-mapped: `¥` / `￥` could refer to `JPY` or
`CNY`, and `$` could refer to `USD` or `HKD`. They return `AMBIGUOUS_CURRENCY` so the agent
asks the user to clarify.

### Modelled Channels (Simulated Fees)

| Channel ID | Display name | Category | Fixed fee (USD) | Intermediary (USD) | Percentage tiers (on post-fixed USD-equivalent) | FX spread | Delivery days |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `bank_wire` | Bank wire (SWIFT) | `delivery` | 25.00 | 15.00 | 0.00% | 0.80% | 2–5 |
| `wise` | Wise | `delivery` | 1.50 | 0.00 | 0.65% up to 1,000; 0.45% up to 10,000; 0.32% above | 0.00% | 1–2 |
| `credit_card` | Credit card | `card_non_delivery` | 0.00 | 0.00 | 1.50% | 0.50% | 0 |
| `paypal_xoom` | PayPal/Xoom | `delivery` | 4.99 | 0.00 | 0.00% | 3.00% | 0–1 |

### Out of Scope

- Live exchange-rate fetching, provider APIs, or API-key management.
- Payment execution, account integration, or transfer initiation.
- Treating the zero-day `credit_card` charge as a delivery channel in arrival comparisons.
- Additional currencies, cryptocurrencies, or precious metals.
- Web UI, persistence layers, or user accounts.
- Tax, regulatory, card-reward, or compliance rules.
- Any claim of real-time pricing parity with a live provider.

## Financial Calculation Specification (Summary)

The single source of truth for all formulas and edge cases is [`docs/spec.md`](docs/spec.md). If
code and specification ever diverge, one of them is a bug.

- **Rate table**: `rates[code]` represents units of `code` per 1 USD, with `rates["USD"] = 1`.
  Pair mid rate is `mid_rate = quantize_10dp(rates[target] / rates[source])` under
  `ROUND_HALF_UP`. That quantized 10-decimal value is both reported and used in all arithmetic.
- **Fee order (send mode)**:
  1. **Fixed fee**: convert `fixed_fee_usd` to the source currency at mid, quantize to the
     source minor unit, and cap at the remaining balance.
  2. **Intermediary fee**: apply the same conversion, quantization, and cap.
  3. **Tiered percentage fee**: pick the first tier where `up_to_usd` is `null` or
     `basis_usd <= up_to_usd`, with `basis_usd = post_fixed_balance / rates[source]` (inclusive
     upper bounds). Charge `quantize_source(balance * rate_percent / 100)`, capped at the
     remaining balance.
  4. **FX conversion**: `hidden_fx_loss = quantize_source(residual * spread_percent / 100)` and
     `net_target = quantize_target(residual * mid_rate * (1 - spread_percent / 100))`.
- **Derived metrics**:
  - `explicit_fees_total = fixed_fee + intermediary_fee + percentage_fee`
  - `total_cost = explicit_fees_total + hidden_fx_loss` (in source currency)
  - `all_in_percentage = quantize_6dp(total_cost / amount_source * 100)`
  - `effective_rate = quantize_8dp(net_target / amount_source)`
- **Rounding and precision**: `ROUND_HALF_UP` throughout — mid rate 10 dp, monetary amounts to
  the currency minor unit (`JPY` 0 dp, all others 2 dp), effective rate 8 dp, all-in percentage
  6 dp.
- **Receive-mode inversion**: finds the **minimum positive source-minor-unit amount `S`** whose
  forward send quote yields `net_target >= requested_target`. The inverse is solved per fee
  tier, rounded **up** to the next source minor tick, and verified against the forward formula.
  `requested_target` is returned alongside `net_target`. Within a tier, overshoot is bounded by
  rounding; targets landing in a tier-boundary gap may step up to the first tick of the higher
  tier (see
  [`docs/decisions/spike-receive-inversion.md`](docs/decisions/spike-receive-inversion.md)).
- **Comparison rules**: `eligible` contains `delivery` channels whose `delivery_days_max <=
  max_delivery_days` (all `delivery` channels if omitted), sorted by `net_target` descending
  with ties broken by channel ID ascending. `savings` equals best eligible `net_target` minus
  worst eligible `net_target` (`"0"` when one channel is eligible, `null` when none), each
  accompanied by a `savings_note`.

## MCP Surface (Resources & Tools)

### Resources (`application/json`, read-only)

| URI | Contents |
| --- | --- |
| `fx://currencies` | Six currencies (code, Chinese name, symbols, minor unit, aliases), the ambiguous-symbol table, `as_of`, `verification_date`, `source`, `demo_data`, and `disclaimer`. |
| `fx://rates/mid-market` | USD-anchored mid-market rates as decimal strings, `base_currency`, `as_of`, `verification_date`, `source`, `source_url`, `derivation`, `demo_data`, and `disclaimer`. |
| `fx://channels` | Four channel fee structures (`fee_order`, `rounding_rule`, `tier_basis`, fixed/intermediary fees, tiers, FX spread, delivery days, category, per-channel `source_url`, `verified_at`, `fees_simulated`, `fees_note`), date/provenance, and `disclaimer`. |

### Tools (read-only, non-destructive, idempotent, closed-world)

| Tool | Key parameters | Behaviour |
| --- | --- | --- |
| `compare_transfer_channels` | `amount: Any` (JSON number or decimal string); `source_currency: str`; `target_currency: str`; `max_delivery_days: Any = None` (integer 0–365 or null); `calc_mode: str = "send"` (`send` / `receive`) | Evaluates all four channels for the pair and optional deadline. Returns ranked `eligible`, `excluded` (with `reason_code`: `DELIVERY_NOT_APPLICABLE` or `TOO_SLOW` and message), `savings`, `savings_currency`, `savings_note`, `mid_rate`, provenance, `fees_simulated`, `fees_note`, and `disclaimer`. In `receive` mode each entry also includes `requested_target`. |
| `calculate_channel_detail` | `amount: Any`; `source_currency: str`; `target_currency: str`; `channel_id: str` (`bank_wire`, `wise`, `credit_card`, `paypal_xoom`); `calc_mode: str = "send"` | Returns the full breakdown for one channel: `channel`, `amount_source`, `net_target`, `requested_target` (receive mode only), `mid_rate`, `breakdown` (`fixed_fee`, `intermediary_fee`, `percentage_fee`, `tier_rate_percent`, `explicit_fees_total`, `residual_principal`, `fx_spread_percent`, `hidden_fx_loss`, `total_cost`, `all_in_percentage`, `effective_rate`), provenance, `fees_simulated`, `fees_note`, and `disclaimer`. |
| `list_supported_options` | None | Returns the six currencies, ambiguous-symbol table, available channels, `as_of`, `source`, `source_url`, `demo_data`, and `disclaimer`. Intended for clarifying choices with the user. |

All monetary values, `mid_rate`, `all_in_percentage`, and `effective_rate` are returned as
decimal strings. Every successful response carries `status: "ok"`.

## Self-Healing Validation Contract

Tool signatures are intentionally permissive at the MCP boundary: `source_currency`,
`target_currency`, `channel_id`, and `calc_mode` are plain `str` (never enums or literals), and
`amount` and `max_delivery_days` are typed `Any` so booleans, nulls, and collections reach the
validator rather than being silently coerced. (Structural schema errors such as missing required
arguments or non-string values for string parameters are rejected by the framework before the
tool executes; see
[`docs/decisions/probe-mcp-argument-validation.md`](docs/decisions/probe-mcp-argument-validation.md).)

Business validation failures are **returned**, never raised, as `status: "validation_error"`
with `error_code`, `field`, `received`, `message`, `valid_options`, and `retry_instruction`:

- `retry_instruction.action == "retry"`: a deterministic fix exists and `corrected_call` is
  ready to run. Retry **once**.
- `retry_instruction.action == "ask_user"`: user input is required; `corrected_call` is `null`,
  `alternative_calls` provides one ready-to-use call per option, and `clarification_question`
  can be asked directly.
- If the single retry also returns `validation_error`, stop looping and escalate to the user
  with `valid_options`.

### Closed Error-Code Enum

| `error_code` | Trigger | Recovery |
| --- | --- | --- |
| `INVALID_CURRENCY` | Unknown currency text. A lowercase/mixed-case 3-letter code such as `usd` receives a deterministic `retry` to `USD`; other unknown values return `ask_user` with all six currencies. | `retry` or `ask_user` |
| `AMBIGUOUS_CURRENCY` | Shared symbol (`¥`, `￥` -> `JPY`/`CNY`; `$` -> `USD`/`HKD`). Never guessed. | `ask_user` with candidates |
| `INVALID_CHANNEL` | Unknown channel ID (e.g., `alipay`) -> `ask_user` with all four channels; mixed-case valid ID (e.g., `WISE`) -> `retry` to `wise`. | `retry` or `ask_user` |
| `INVALID_AMOUNT` | Boolean, `null`, list/object, NaN/Infinity, zero, negative, malformed string (symbols, commas, exponents), value above `1000000000`, or more decimal places than the relevant currency's minor unit (source in send mode, target in receive mode). | `ask_user` |
| `SAME_CURRENCY` | Source and target resolve to the same currency. | `ask_user` with the other five currencies |
| `INVALID_CALC_MODE` | Not `send` or `receive`; mixed case such as `SEND` gets a deterministic `retry`; otherwise `ask_user`. | `retry` or `ask_user` |
| `INVALID_DELIVERY_DAYS` | Not an integer in `[0, 365]` (excluding `null`/omitted). A numeric string such as `"3"` gets a deterministic `retry` to `3`; booleans, fractions, and out-of-range values return `ask_user`. | `retry` or `ask_user` |

Because `美金` is a **valid alias for `USD`**, passing it as `source_currency` succeeds. The
actual validation envelope below is returned when `source_currency` is `美金` and
`target_currency` is the ambiguous symbol `¥`:

```json
{
  "status": "validation_error",
  "error_code": "AMBIGUOUS_CURRENCY",
  "field": "target_currency",
  "received": "¥",
  "message": "Ambiguous currency symbol '¥' for target_currency: it could mean JPY (日元), CNY (人民币). The symbol is never guessed; ask the user to choose an explicit code.",
  "valid_options": [
    {
      "code": "JPY",
      "chinese_name": "日元",
      "symbols": ["JP¥", "円"],
      "minor_unit": "0",
      "aliases": ["日圆", "Japanese yen", "yen"]
    },
    {
      "code": "CNY",
      "chinese_name": "人民币",
      "symbols": ["CN¥", "元"],
      "minor_unit": "2",
      "aliases": ["RMB", "CN-yen", "Chinese yuan", "yuan"]
    }
  ],
  "retry_instruction": {
    "action": "ask_user",
    "message": "Ask the user to choose one of JPY (日元), CNY (人民币), then call the tool with that code using the matching entry in alternative_calls. If a retry also returns validation_error, stop retrying and ask the user to choose from valid_options.",
    "corrected_call": null,
    "alternative_calls": [
      {
        "tool": "compare_transfer_channels",
        "arguments": {
          "amount": 5000,
          "source_currency": "USD",
          "target_currency": "JPY",
          "max_delivery_days": 3,
          "calc_mode": "send"
        }
      },
      {
        "tool": "compare_transfer_channels",
        "arguments": {
          "amount": 5000,
          "source_currency": "USD",
          "target_currency": "CNY",
          "max_delivery_days": 3,
          "calc_mode": "send"
        }
      }
    ],
    "clarification_question": "Which currency did you mean by '¥': JPY (日元), CNY (人民币)?"
  }
}
```

## Quickstart & MCP Client Integration

### Prerequisites

- Python **3.11 or newer** (CI and `.python-version` are pinned to 3.13).
- [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync --frozen
```

Start the server over stdio:

```bash
uv run fx-comparator-mcp
```

The console script `fx-comparator-mcp` invokes `fx_comparator_mcp.server:main`. It loads the
packaged JSON datasets once and performs no network, file-write, or payment actions.

### MCP Inspector

Inspector requires Node.js / `npx`. On Windows:

```bash
uv sync --frozen
npx @modelcontextprotocol/inspector .venv/Scripts/fx-comparator-mcp.exe
```

On macOS or Linux, use `.venv/bin/fx-comparator-mcp`. For headless inspection:

```bash
npx @modelcontextprotocol/inspector --cli .venv/Scripts/fx-comparator-mcp.exe --method tools/list
npx @modelcontextprotocol/inspector --cli .venv/Scripts/fx-comparator-mcp.exe --method resources/list
```

### Claude Desktop / Cursor / Other `mcpServers` Hosts

Run `uv sync --frozen` once first, then replace `/path/to/fx-comparator-mcp` with the absolute
path to your checkout:

```json
{
  "mcpServers": {
    "fx-comparator": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/path/to/fx-comparator-mcp",
        "fx-comparator-mcp"
      ]
    }
  }
}
```

Alternatively, point the host directly to the installed console script
(`.venv/bin/fx-comparator-mcp` on macOS/Linux or `.venv\Scripts\fx-comparator-mcp.exe` on
Windows) with an empty `args` array.

> **Agent-side rule of thumb:** extract intent only, call the tools for every number, apply a
> deterministic `retry` at most once, prompt the user for `ask_user` outcomes, and relay the
> provenance fields (`as_of`, `source`, `source_url`, `demo_data`, `fees_simulated`,
> `disclaimer`).

## Reproducible End-to-End Demo

```bash
uv run python scripts/demo.py
```

The demo script drives the real in-memory MCP server through a scripted stub agent and exits
non-zero if any pinned value drifts. It demonstrates two flows:

1. **Deadline-constrained tuition transfer** — *"I want to convert 5,000 USD to JPY for tuition
   and it has to arrive within 3 days."* Calling `compare_transfer_channels` with
   `amount=5000`, `source_currency="USD"`, `target_currency="JPY"`, and `max_delivery_days=3`
   ranks **Wise** #1 (`804932` JPY net, `0.45%` tier, `23.99` USD total cost, `0.00` hidden FX
   loss) and **PayPal/Xoom** #2 (`783765` JPY net, `154.84` USD total cost). **Bank wire
   (SWIFT)** is excluded as `TOO_SLOW` (5-day maximum exceeds the 3-day deadline by 2 days), and
   **Credit card** is excluded as `DELIVERY_NOT_APPLICABLE`. Savings are `21167` JPY. A follow-up
   `calculate_channel_detail` call for `wise` reports fixed fee `1.50`, percentage fee `22.49`,
   total cost `23.99`, all-in `0.479800%`, effective rate `160.98640000`, and net `804932` JPY,
   matching the comparison entry field-for-field.
2. **Chinese-alias self-healing** — *"Convert 5,000 美金 to ¥ and tell me which channel delivers
   the most."* `美金` resolves to `USD`; `¥` triggers `AMBIGUOUS_CURRENCY` on `target_currency`
   with candidates `JPY` and `CNY`, `action: "ask_user"`, and one ready-to-use call per
   candidate. Once the user picks `JPY`, the retried call succeeds with the same top result
   (Wise, `804932` JPY, savings `21167` JPY). A second scenario sends `usd` -> `usd`: the first
   call returns `INVALID_CURRENCY` on `source_currency` with a deterministic `retry` to `USD`;
   when that single retry fails on `target_currency`, the agent stops and asks the user with
   all six valid options instead of looping.

**Receive-mode reverse calculation** (not included in `scripts/demo.py`; test it in Inspector
or any MCP host) — *"How much USD do I need to send so the recipient receives 800,000 JPY with
Wise?"* Call `calculate_channel_detail` with `amount=800000`, `source_currency="USD"`,
`target_currency="JPY"`, `channel_id="wise"`, and `calc_mode="receive"`. Expected output:
`amount_source` = `4969.38` USD, `requested_target` and `net_target` = `800000` JPY, total cost
= `23.86` USD, all-in = `0.480140%`, and effective rate = `160.98587751`.

A manual host acceptance checklist is available in
[`docs/agent-host-checklist.md`](docs/agent-host-checklist.md).

## Data Provenance, Benchmarking & Testing

### Packaged Datasets (`src/fx_comparator_mcp/data/`)

- `currencies.json`: `as_of` and `verification_date` `2026-12-23`, `source` *"ISO 4217 currency
  metadata with curated Chinese names, aliases and unambiguous symbols"*, `demo_data: true`.
- `mid_market_rates.json`: ECB euro foreign exchange reference rates for **2026-12-23**,
  rebased to USD. Recorded ECB legs: `EUR/USD = 1.0678`, `EUR/JPY = 172.73`; derived
  `USD/JPY = 172.73 / 1.0678 = 161.7625023413` (10 dp, `ROUND_HALF_UP`). Packaged rates:
  `USD 1`, `JPY 161.7625023413`, `CNY 6.7030342761`, `EUR 0.9365049635`,
  `GBP 0.7835737029`, `HKD 7.8371417869`. These are dated public reference values, not live
  quotes.
- `channels.json`: `as_of` and `verification_date` `2026-12-23`, `source` *"Manually maintained
  simulated channel fee schedule calibrated against publicly published pricing pages"*,
  `demo_data: true`. Each channel includes a pricing reference URL, `verified_at` date, and
  `fee_note`; all fees, spreads, and delivery windows are simulated.

### Benchmark Fixture (Snapshot-as-Oracle)

- File: `tests/fixtures/benchmark_usd_jpy_2026-12-23.json` (`fixture_id`:
  `benchmark-usd-jpy-2026-12-23`, `recorded_at`: `2026-12-24T00:25:22+08:00`,
  `reference_date`: `2026-12-23` [Wednesday business day], `review_by`: `2027-03-23`).
- Matrix: `100 / 1000 / 5000 / 10000 / 25000` USD -> JPY using the recorded ECB mid
  `161.7625023413` and the simulated Wise channel (1.50 USD fixed, 0.65% / 0.45% / 0.32%
  tiers, 0% spread). Expected values are asserted offline with **zero tolerance**
  (`tests/test_benchmark_offline.py`).
- A one-time Wise public comparison-page sample was captured on 2026-12-23 (page mid `161.92`)
  for calibration insight. Recorded simulated-vs-public net differences across the matrix are
  `+46`, `-274`, `-456`, `-1,977`, and `-1,292` JPY. **Real-time parity with Wise pricing is not
  claimed**; see [`docs/benchmark.md`](docs/benchmark.md) for the fixture and refresh procedure.

### Verification Commands

```bash
uv sync --frozen                                    # install from committed uv.lock
uv run pytest                                       # all tests; opt-in live checks skipped by default
uv run pytest -q -m "not live"                      # offline suite only (mirrors CI)
uv run ruff check .                                 # lint
uv run mypy                                         # strict type check of src/
uv run pytest -q tests/test_no_float_calculator.py  # static no-float AST gate
RUN_LIVE_BENCHMARK=1 uv run pytest -m live -q       # opt-in live drift check (network; never in CI)
uv lock --check                                     # verify committed lockfile is current
```

On PowerShell, set `$env:RUN_LIVE_BENCHMARK = "1"` before running the live-check command. The
live check fails if the ECB mid drifts more than 5%, the Wise public quote drifts more than 10%,
or `review_by` has passed.

### Testing Seams

- **Pure calculator seam** — deterministic unit, golden, and property tests call
  `calculate_send_quote`, `calculate_receive_quote`, and `compare_channels` directly.
- **Protocol seam** — `tests/mcp_helpers.py` drives an in-memory `mcp.Client` against
  `build_server()`, verifying tool names, resource URIs, structured payloads, and
  `validation_error` envelopes.
- **Static no-float guard** — `tests/test_no_float_calculator.py` parses `calculator.py` with
  `ast` and rejects float/complex literals, `float`/`round`/`complex` calls, constant true
  division, and non-pure imports.

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs `uv lock --check`,
`uv sync --frozen --python 3.13`, `ruff check .`, `mypy`,
`pytest -q tests/test_no_float_calculator.py`, and `pytest -q -m "not live"` with
`--offline --no-sync`.

## Disclaimer, Trademarks & License

### Disclaimer

This is an **undergraduate fintech coursework project**, open-sourced for learning and
exchange only. It does **not** provide financial, FX, tax or legal advice, and nothing it
produces is a quote, an offer to exchange currency, or a live executable price. Exchange rates
are **dated static public reference rates** (an ECB daily snapshot) that do not update
automatically and may be outdated; channel fees, spreads and delivery windows are **simulated
estimates** maintained for learning and may differ materially from actual provider pricing.
This server cannot control how downstream LLM hosts or agents paraphrase, omit disclaimers
from, or display its outputs. The software is provided **"as is"**, without warranty of any
kind, express or implied, and the authors accept no liability for any loss arising from real
transfer decisions made using its output. Always verify actual fees and rates directly with
the provider before sending money. The one-line disclaimer returned in tool payloads is:
*"Learning-project demo: fees are simulated, rates are dated public reference values, not a
quote or financial advice; channel names are used nominatively only."*

### Trademarks

Channel and provider names referenced in this repository — including **Wise**,
**PayPal/Xoom**, **Wells Fargo**, **SWIFT**, and **European Central Bank** — are trademarks or
names of their respective owners. They are used **nominatively** solely to describe educational
comparison scenarios and public pricing references. No affiliation, sponsorship, partnership, or
endorsement by or with any of them is implied or claimed. Any public pricing sample in the
benchmark fixture is a one-time dated reference, and this project makes no claim of real-time
equality with any provider's live pricing.

### License

Original code, documentation and scripts in this repository are released under the
**MIT License**. Copyright (c) 2026 YUAN Xiangtong. See [`LICENSE`](LICENSE) for the full
text. The MIT License does **not** grant rights to third-party trademarks, referenced
exchange-rate data, or one-time public pricing samples, which remain subject to their
respective owners' terms.