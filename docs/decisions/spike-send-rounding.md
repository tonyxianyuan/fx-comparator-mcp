# Spike: send-mode rounding across all six currencies

- **Date**: 2026-12-23
- **Script**: `scripts/spikes/send_rounding_probe.py`
- **Command**: `uv run python scripts/spikes/send_rounding_probe.py`
- **Status**: recorded before `calculator.py` quantisation was finalised.

## Question

Does quantising every fee component in the source currency minor unit, then quantising
`net_target` in the target currency minor unit with `ROUND_HALF_UP`, remain stable across all
ordered pairs of the six currencies (including JPY with zero decimal places), and how large
can the rounding gaps in the conservation identities become?

## Candidate formula probed

1. `fixed = q_s(fixed_fee_usd * rates[source])`
2. `intermediary = q_s(intermediary_fee_usd * rates[source])`
3. `basis_usd = (amount - fixed - intermediary) / rates[source]`; tier chosen with inclusive
   `up_to_usd` thresholds
4. `percentage = q_s(basis_source * rate_percent / 100)`
5. `hidden = q_s(residual * spread / 100)`
6. `net = q_t(residual * mid_rate * (1 - spread))`
7. `total = fixed + intermediary + percentage + hidden`

`q_s` / `q_t` are half-up quantisers at the source / target minor unit; `mid_rate` is the
10-decimal USD-cross rate.

## Results (325 non-negative-residual cases: 30 pairs x 4 channels x 3 amounts)

| Metric | Value |
| --- | --- |
| Maximum deviation of quantised `net` from raw pre-quantisation net | `0.4991384567936` target minor units |
| Maximum gap in the mid-conversion identity (`q_t(residual*mid) - net` vs `hidden*mid`) | `5.4155624614` target minor units (GBP -> HKD, credit card, 5,000 GBP) |
| Ratio-dependent step size causing that gap | 1 GBP minor unit = 0.01 GBP = ~0.10 HKD = ~10 HKD minor units |
| Cases where explicit fees exceeded the amount | 35 (all tiny source amounts, e.g. 100 JPY < bank-wire fixed fees) |
| Source-fee quantisation examples | Wise JPY fixed fee: raw `242.643753511950` -> `243`; PayPal/Xoom JPY: raw `807.194886683087` -> `807` |

## Decisions

1. **Half-up at the target minor unit is stable**: the net deviation never exceeds half a
   target minor unit, so `net_target` is defined as that single half-up quantisation.
2. **Quantise fee components at the source minor unit**: this keeps every charged amount
   representable in the currency the payer actually sends. The mid-conversion identity gap
   is not a bug: when one source minor unit is worth several target minor units (GBP->HKD),
   rounding the hidden FX loss in the source currency moves the target-side equivalent by up
   to half a source minor unit converted at mid. Tests therefore assert the identity with
   the bound `1 target minor unit + 0.5 * source_minor * mid_rate`, not a fixed constant.
3. **Fee capping**: amounts smaller than the explicit fees are handled by capping each
   deduction at the remaining balance (documented in `docs/spec.md` §2), so the calculator
   never produces negative residuals. The probe skipped those 35 cases; calculator tests
   cover the capped path separately.
4. The 10-decimal quantised mid rate is used for every calculation in a quote, so hand
   calculations reproduce server output exactly.

## Reproduce

```bash
uv run python scripts/spikes/send_rounding_probe.py
```

Expected output begins with `pairs_probed=325` and
`max_net_quantisation_error_in_target_minor_units=0.4991384567936`.
