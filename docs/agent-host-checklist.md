# Manual Agent-host acceptance checklist

Use this checklist when walking the server through a desktop Agent host (any MCP host that
can launch a stdio server with the `mcpServers` configuration in the README). The same two
canonical flows are automated offline by `scripts/demo.py`.

## Setup

- [ ] `uv sync --frozen` has been run in the repository root.
- [ ] The host is configured with the `fx-comparator` `mcpServers` entry from the README
      (replace the absolute path) and shows the server as connected.
- [ ] The host lists three tools (`list_supported_options`, `calculate_channel_detail`,
      `compare_transfer_channels`) and three resources (`fx://currencies`,
      `fx://rates/mid-market`, `fx://channels`).
- [ ] Optional: `list_supported_options` shows six currencies and four channels, with
      `demo_data: true` and the short disclaimer.

## Flow A: compare 5,000 USD to JPY with a 3-day deadline

- [ ] Prompt the host in natural language:
      `I want to convert 5,000 USD to JPY for tuition and it has to arrive within 3 days.`
- [ ] The host calls `compare_transfer_channels` with amount `5000`, source `USD`, target
      `JPY`, `max_delivery_days` `3` (it must not do the FX arithmetic itself).
- [ ] The answer ranks **Wise** first with **804,932 JPY** net, total cost **23.99 USD**,
      tier **0.45%**, hidden FX loss **0.00**.
- [ ] **PayPal/Xoom** is ranked second with **783,765 JPY** net, total cost **154.84 USD**.
- [ ] **Bank wire (SWIFT)** is listed as excluded with `TOO_SLOW` and an explanation that
      its 5-day maximum exceeds the 3-day deadline by 2 days.
- [ ] **Credit card** is listed as excluded with `DELIVERY_NOT_APPLICABLE` because it is a
      zero-day card charge, not a transfer arrival channel.
- [ ] Savings are reported as **21,167 JPY** (best net minus worst eligible net).
- [ ] The answer mentions the dated reference rate / simulated-fee demo nature (demo flag,
      source and disclaimer are present in the tool payload).
- [ ] Follow-up prompt: `Show me Wise's fee breakdown.` The host calls
      `calculate_channel_detail` for `wise` and reports fixed fee `1.50 USD`, percentage
      fee `22.49 USD` (0.45%), no intermediary fee, hidden FX loss `0.00`, total cost
      `23.99 USD`, all-in `0.479800%`, effective rate `160.98640000`, net `804,932 JPY`,
      matching the comparison entry.

## Flow B: invalid first attempt with Chinese currency names / ambiguous symbol and self-healing

- [ ] Fresh conversation prompt:
      `Convert 5,000 美金 to ¥ and tell me which channel delivers the most.`
- [ ] The host accepts the Chinese alias `美金` as USD and does not guess `¥` as JPY or CNY.
      The tool returns `status: validation_error`, `error_code: AMBIGUOUS_CURRENCY`,
      `field: target_currency`, and candidates `JPY (日元)` and `CNY (人民币)` with
      `retry_instruction.action: ask_user`.
- [ ] The host asks the user to choose between JPY and CNY instead of silently picking one.
- [ ] User answers `JPY`; the host retries with target currency `JPY` and succeeds with the
      same top result as Flow A (Wise, 804,932 JPY, savings 21,167 JPY).
- [ ] Lowercase-code repair (optional extra check): prompt with `usd`; the tool returns
      `INVALID_CURRENCY` with `retry_instruction.action: retry` and a corrected call using
      `USD`, which succeeds on retry.
- [ ] Second-failure escalation check: after one corrected retry still fails (for example
      `Convert 5,000 usd to usd`), the host stops retrying, presents the valid options and
      asks the user, instead of looping or calling again.

## Walkthrough result

- **Date**: 2026-12-24 (local +08:00)
- **Environment**: no desktop Agent host application was configured in the development
  environment, so the walkthrough was performed with the scripted stub agent in
  `scripts/demo.py` over the real MCP protocol (`mcp.Client` against `build_server()`),
  cross-checked with the MCP Inspector CLI (`tools/list`, `resources/list`,
  `resources/read`, `tools/call`).
- **Flow A**: passed. The comparison output matched every checked value (Wise first at
  804,932 JPY / 0.45% / 23.99 USD total cost; PayPal/Xoom second at 783,765 JPY; bank wire
  `TOO_SLOW` with a 2-day gap; credit card `DELIVERY_NOT_APPLICABLE`; savings 21,167 JPY).
  The detail follow-up matched the comparison breakdown field-for-field.
- **Flow B**: passed. Sending `美金` + `¥` returned `AMBIGUOUS_CURRENCY` with candidates
  JPY and CNY; after the simulated user chose JPY, the retry succeeded with the same top
  result. The second-failure scenario stopped after one corrected retry, surfaced the valid
  options and asked the user without making a further tool call.
- **Notes / follow-ups**: a human desktop Agent-host run can follow this checklist
  unchanged once a host is configured with the README `mcpServers` snippet.
