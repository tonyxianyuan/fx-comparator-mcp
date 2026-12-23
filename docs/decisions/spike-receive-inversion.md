# Spike: receive-mode inversion at tier boundaries and upward rounding

- **Date**: 2026-12-23
- **Script**: `scripts/spikes/receive_inversion_probe.py`
- **Command**: `uv run python scripts/spikes/receive_inversion_probe.py`
- **Status**: recorded before the receive-mode implementation was finalised.

## Question

Given a desired target amount, we want the minimum gross source amount that is a multiple
of the source currency minor unit whose send-mode net is at least the target. Does that
amount always land within one target minor unit of the target, and what happens at Wise's
tier boundaries?

## Method

For all 30 ordered currency pairs and all four channels, the probe finds the minimal
source amount by independent binary search over the forward send formula (send mode was
already implemented and accepted in issue #3). Targets include round values and values
around Wise's 1,000 USD / 10,000 USD tier boundaries, plus "gap" targets one target minor
unit above the maximum net reachable in the lower tier.

## Results

| Metric | Result |
| --- | --- |
| Total samples (unique targets) | 713 |
| Tier-boundary-related samples | 233 |
| Gap samples (target above lower-tier maximum net) | 60 |
| Pairs where overshoot can reach at least one target minor unit | 15 of 30 (e.g. CNY->HKD, EUR->USD, GBP->EUR, GBP->HKD) |
| Samples with overshoot >= 1 target minor unit (non-gap) | 136 |
| Worst non-gap overshoot | 8 target minor units (GBP->CNY, bank wire, target 1,000.00, required 149.19 GBP, net 1,000.08) |
| Worst gap overshoot | 10,201 target minor units (GBP->HKD, Wise, target 78,018.69, required 7,836.92 GBP, net 78,120.70) |
| `net(required) >= target` and `net(required - one source minor) < target` | true for all 713 samples |
| Within-tier reachable-step bound holds for all non-gap samples | true |

## Findings that amend the spec (spike wins)

1. **"Within one target minor unit" cannot hold for every pair.** The required source
   amount is a multiple of the source currency minor unit. One source minor step moves the
   net by approximately `q_s * mid * (1 - spread)`, which can exceed one target minor unit
   (e.g. 1 GBP penny = ~8.55 CNY fen; 1 USD cent = ~1.62 JPY). Within a tier the minimum
   feasible amount therefore overshoots by less than
   `ceil(q_s * mid * (1 - spread) / q_t)` target minor units. This equals at most one
   target minor unit when that step is at most two target minor units (e.g. USD->JPY), but
   not in general (worst observed: 8 target minor units for GBP->CNY).
2. **Tier-boundary gaps produce larger overshoot.** Wise's percentage rate drops at
   `basis_usd = 1,000` and `10,000`. Because net is the bare `net_target` of the forward
   formula, the first tick above the boundary jumps upward by the fee-rate reduction. A
   target between the lower tier's best net and the boundary tick's net is reached by that
   boundary tick, so the overshoot can be large (observed up to 102.01 HKD for GBP->HKD at
   the 10,000 USD basis boundary). This is deterministic and follows from the normative
   minimal-source definition; the inverse must not switch to a blended rate.
3. **Upward rounding to the source minor unit is nonetheless well defined**: the minimum
   exists, `net(required) >= target`, one source minor unit less fails, and
   `send(required)` reproduces the receive breakdown exactly.

## Decisions recorded before implementation

- Receive mode is defined as the minimum positive multiple of the source minor unit whose
  send-mode net is at least the requested target.
- The inverse is solved piecewise per tier in ascending source range order using the
  analytic inverse on the same quote side as send (`target / (mid * (1 - spread))`,
  then un-applying the tier percentage fee, then adding fixed/intermediary fees), and the
  result is verified with the forward send formula, including tier membership.
- Tier bounds use inclusive upper thresholds: tier 0 covers `basis_usd <= up_to_0`, later
  tiers cover `previous_up_to < basis_usd <= up_to`. The first tick of the higher tier is
  selected when the target is in a boundary gap.
- Property tests use the general reachable-step bound for non-gap targets and a separate
  explicit tier-boundary-gap test for the jump case. Minimality
  (`net(required - q_s) < target`) and `net(required) >= target` are asserted everywhere.

## Reproduce

```bash
uv run python scripts/spikes/receive_inversion_probe.py
```

Expected key lines: `samples=713`, `gap_cases=60`, `worst_overshoot_in_target_minor_units=8`,
`worst_gap_overshoot_in_target_minor_units=10201`.
