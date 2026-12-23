# FX Comparator — Normative Specification

This document is the single source of truth for the fee order, rounding rules, spread
direction and comparison semantics. Where the code and this document disagree, one of them is
a bug.

## 1. Conventions

- **Money arithmetic**: `decimal.Decimal` only. No float literal, float cast or binary
  floating-point operation is permitted in `calculator.py` (enforced by an AST static check).
- **Rounding mode**: `ROUND_HALF_UP` everywhere.
- **Scale**:
  | Quantity | Scale |
  | --- | --- |
  | Mid-market rate | 10 decimal places |
  | Money amounts in a currency | that currency's minor unit (`JPY`: 0 dp; `USD`/`CNY`/`EUR`/`GBP`/`HKD`: 2 dp) |
  | Effective rate | 8 decimal places |
  | All-in percentage | 6 decimal places (percentage points, e.g. `0.480000` means 0.48%) |
- **Rate table**: `rates[code]` is units of `code` per 1 `USD`; `rates["USD"] = 1`.
- **Mid rate for a pair**: `mid_rate(A -> B) = quantise_10dp(rates[B] / rates[A])`.
  The quantised 10-decimal mid rate is the value reported and the only rate used in that
  quote's arithmetic, so every number can be reproduced by hand.
- **Fee currency**: the channel dataset states `fixed_fee_usd` and `intermediary_fee_usd` in
  USD. They are converted to the source currency at the mid rate:
  `fee_source = quantise_minor(fee_usd * rates[source])`, i.e. `rates[source]` source units
  per USD.
- **Currency amounts are never silently rounded**: a user-supplied amount with more decimal
  places than the relevant currency's minor unit is rejected with `INVALID_AMOUNT`. Every
  derived money amount is quantised with `ROUND_HALF_UP` once, at the step that defines it.

## 2. Send mode (normative algorithm)

Inputs: `amount` in `source` currency (gross amount the sender pays), `source != target`,
channel record, rate table, currency metadata.

Let `q_s` be the source currency minor unit and `q_t` the target currency minor unit.
Every balance below is in the source currency.

1. **Fixed fee deduction**
   - `fixed_raw = quantise_s(channel.fixed_fee_usd * rates[source])`
   - `fixed_charged = min(fixed_raw, balance)`
   - `balance = balance - fixed_charged`
2. **Intermediary fee deduction**
   - `intermediary_raw = quantise_s(channel.intermediary_fee_usd * rates[source])`
   - `intermediary_charged = min(intermediary_raw, balance)`
   - `balance = balance - intermediary_charged`
3. **Tiered percentage fee**
   - `basis_source = balance` (post-fixed balance)
   - `basis_usd = basis_source / rates[source]` (USD-equivalent at mid)
   - Tier selection: the first tier whose `up_to_usd` is `null` or `basis_usd <= up_to_usd`.
     Thresholds are **inclusive** upper bounds on the post-fixed USD-equivalent.
   - `percentage_raw = quantise_s(basis_source * rate_percent / 100)`
   - `percentage_charged = min(percentage_raw, balance)`
   - `balance = balance - percentage_charged`
4. **FX conversion at the spread**
   - `residual_principal = balance`
   - `hidden_fx_loss = quantise_s(residual_principal * fx_spread_percent / 100)`
   - `net_target = quantise_t(residual_principal * mid_rate * (1 - fx_spread_percent / 100))`

The `min(..., balance)` cap only binds when a sender's amount is smaller than the channel's
explicit fees; it guarantees fees never exceed the amount sent, `net_target >= 0` and
`total_cost <= amount`. For ordinary amounts the cap is inactive.

Derived fields:

- `explicit_fees_total = fixed_charged + intermediary_charged + percentage_charged`
- `total_cost = explicit_fees_total + hidden_fx_loss` (in source currency)
- `all_in_percentage = quantise_6dp(total_cost / amount * 100)`
- `effective_rate = quantise_8dp(net_target / amount)`

Conservation identities used by tests:

- `fixed_charged + intermediary_charged + percentage_charged + hidden_fx_loss == total_cost`
  (exact)
- `all_in_percentage / 100 * amount` equals `total_cost` up to percentage quantisation
  (within one source minor unit for ordinary amounts)
- Mid conversion identity for the residual:
  `residual_principal * mid_rate * (1 - spread) = net_target` before target quantisation, so
  `quantise_t(residual_principal * mid_rate) - net_target` equals `hidden_fx_loss * mid_rate`
  up to one target minor unit plus half a source minor unit converted at mid.

## 3. Receive mode (normative algorithm)

Inputs: `target_amount` the recipient must receive (in `target` currency), channel, rate
table, currency metadata.

The receive quote is defined as the **minimum gross source amount** `S` such that:

- `S` is a positive multiple of the source currency minor unit `q_s` (rounded up in the
  payer's favour), and
- the send-mode net for `S` is at least `target_amount`.

Inversion uses the same quote side as send: for each fee tier in ascending source range
order we take the analytic inverse `target / (mid_rate * (1 - spread))`, un-apply that
tier's percentage fee and add the fixed and intermediary fees, round the result up to the
next source-minor tick, and verify it with the forward send formula (including tier
membership). The first tier with a feasible tick yields the selected amount: it is the
smallest source-minor multiple whose resulting send quote has `net_target >= target`.
One source minor unit less must fail to reach the target.

Tier bounds use the same inclusive thresholds as send: tier 0 covers
`basis_usd <= up_to_0`; later tiers cover `previous_up_to < basis_usd <= up_to`.
Between tiers there can be a **boundary gap**: the net achievable at the last tick of a
lower tier and the net at the first tick of the next tier differ by more than one source
step because the percentage rate drops at the boundary. A target falling in that gap is
reached minimally by the first tick of the higher tier, so its overshoot equals the
boundary jump. This is required by the minimal-source definition and is never smoothed by
a blended rate.

The returned breakdown is the send-mode breakdown evaluated at the selected `S`, plus
`requested_target` and `net_target`. Overshoot bounds proven by the spike
(`docs/decisions/spike-receive-inversion.md`):

- Within a tier: `0 <= net_target - target < ceil(q_s * mid_rate * (1 - spread) / q_t) * q_t`.
  This is at most one target minor unit only when the source minor step is worth at most
  two target minor units (e.g. USD -> JPY); for pairs such as GBP -> CNY it can be several
  target minor units (observed worst: 8).
- At a tier-boundary gap: overshoot equals the jump to the first tick of the higher tier
  (observed worst: 102.01 HKD for GBP -> HKD, Wise, at the 10,000 USD basis boundary).
- Everywhere: `net_target >= target` and `net_target(required - q_s) < target`.

## 4. Comparison semantics

- Compute the send or receive quote for all four channels.
- **Eligibility**: a channel is eligible iff its category is `delivery` and
  `delivery_days_max <= max_delivery_days` (when a deadline is supplied). When no deadline is
  supplied every `delivery` channel is eligible.
- A `card_non_delivery` channel is **always** excluded with reason code
  `DELIVERY_NOT_APPLICABLE`, even when no deadline is supplied or
  `max_delivery_days = 0`.
- A delivery channel whose `delivery_days_max > max_delivery_days` is excluded with reason
  code `TOO_SLOW`; the message states the requested maximum and the exceeded gap in days.
- Eligible channels are sorted by `net_target` descending (ties broken by channel id
  ascending for determinism).
- `savings = best.net_target - worst.net_target` among eligible channels (in target
  currency). With exactly one eligible channel, `savings = 0` with an explicit note. With no
  eligible channel, `savings = null` with a note.
- Every comparison response carries `mid_rate`, `as_of`, `source`, `demo_data` and the
  disclaimer.
- `calc_mode` defaults to `"send"`; `"receive"` is supported.

## 5. Response envelope and validation

Every tool response has `status` equal to `"ok"` or `"validation_error"`.

- Success: the tool-specific payload plus `mid_rate` (where a conversion is involved),
  `as_of`, `source`, `source_url`, `demo_data`, `disclaimer` and any simulated-data labels.
- Business validation failure: returned (never raised) as

  ```json
  {
    "status": "validation_error",
    "error_code": "INVALID_CURRENCY",
    "field": "source_currency",
    "received": "...",
    "message": "...",
    "valid_options": [...],
    "retry_instruction": {
      "action": "retry | ask_user",
      "message": "... retry once; if it fails again ask the user ...",
      "corrected_call": {"tool": "...", "arguments": {...}} | null,
      "alternative_calls": [{"tool": "...", "arguments": {...}}, ...],
      "clarification_question": "..." | null
    }
  }
  ```

  - `valid_options`: for currencies, objects `{code, chinese_name, symbols, minor_unit,
    aliases}`; for channels, objects `{id, display_name, category, delivery_days_min,
    delivery_days_max}`; for `calc_mode`, `["send", "receive"]`; for amount and delivery-day
    errors, `[]` because the valid set is a numeric constraint stated in `message`.
  - `retry_instruction.action == "retry"`: a deterministic repair exists (lowercase
    three-letter currency code, mixed-case channel id or calc_mode, numeric-string delivery
    days); `corrected_call` is a ready-to-use tool call.
  - `retry_instruction.action == "ask_user"`: the correct value depends on the user's
    intent or requires a choice (ambiguous symbol, unknown currency/channel, invalid
    amount, same currency, unsupported calc_mode). `corrected_call` is `null`;
    `alternative_calls` contains one ready-to-use call per valid candidate where a choice
    exists, and `clarification_question` is a ready-to-ask question. No value is guessed.
  - Every `retry_instruction.message` states the escalation rule: apply the retry once;
    if it also returns `validation_error`, stop and ask the user to choose from
    `valid_options`.
- Closed error-code enum: `INVALID_CURRENCY`, `AMBIGUOUS_CURRENCY`, `INVALID_CHANNEL`,
  `INVALID_AMOUNT`, `SAME_CURRENCY`, `INVALID_CALC_MODE`, `INVALID_DELIVERY_DAYS`.
  The argument-coercion probe is recorded in
  `docs/decisions/probe-mcp-argument-validation.md`: currency, channel and `calc_mode`
  parameters are plain `str`; `amount` is typed `Any` so booleans/nulls/collections reach
  the validator instead of being coerced by the framework.
- Currency arguments are plain strings. Lookup order:
  1. exact three-letter uppercase code (`USD`) -> accepted;
  2. exact match in the currency's Chinese name, aliases or unambiguous symbols -> accepted;
  3. exact match in the ambiguous-symbol table -> `AMBIGUOUS_CURRENCY` listing candidate
     codes (never guessed);
  4. anything else (including lowercase codes such as `usd`) -> `INVALID_CURRENCY` with the
     full options list.
- Amount validation accepts JSON numbers (integers or decimals) or strings, converting the
  received JSON value through its decimal string form (`Decimal(str(value))`) before any
  arithmetic; booleans, NaN, infinity, zero, negative values, malformed strings (symbols,
  commas, exponents, empty text), values above `1000000000`, and values with more decimal
  places than the relevant currency's minor unit (source currency in send mode, target
  currency in receive mode) are rejected. JSON floats therefore never take part in
  arithmetic: they become `Decimal` at the entry boundary, and the calculator itself
  contains no float operations.
- `max_delivery_days` validation accepts `None` (no deadline) or an integer in
  `[0, 365]`; numeric strings are corrected to integers, booleans/floats with a fractional
  part/out-of-range values return `INVALID_DELIVERY_DAYS`.

## 6. Rounding spike record

The send-mode quantisation above was probed across all 30 ordered currency pairs, four
channels and amounts 100 / 1,000 / 5,000 before the calculator was finalised. Outcome and
numbers are recorded in `docs/decisions/spike-send-rounding.md`.
