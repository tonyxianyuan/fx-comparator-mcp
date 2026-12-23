# fx-comparator-mcp

An MCP (Model Context Protocol) server for comparing the real cost of cross-border money transfers: mid-market FX conversion, fixed fees, intermediary fees, tiered percentage fees and hidden FX spreads across several channels.

The LLM only extracts intent (amount, currencies, maximum acceptable delivery days) from natural language; every number is computed deterministically in Python with `decimal.Decimal`. The server is stateless and read-only.

> **Disclaimer**: This is an undergraduate fintech coursework project, open source for learning and exchange only. It is not a quote, financial advice, or an offer to exchange currency. Exchange rates are public reference rates captured at a stated timestamp; channel fees, spreads and delivery times are manually maintained simulated values and may differ from real pricing. Channel names and trademarks belong to their respective owners and are used nominatively for comparison only, implying no affiliation or endorsement.

The full specification lives in this repository's issue tracker (see the `ready-for-agent` label).

## Requirements

- Python 3.11 or newer (the project is developed and locked on Python 3.13)
- [`uv`](https://docs.astral.sh/uv/)

## Install and run

```bash
uv sync --frozen
uv run fx-comparator-mcp
```

The server speaks MCP over stdio. It exposes `fx://currencies` and
`fx://rates/mid-market` resources plus a `list_supported_options` tool.

## Development workflow

Run the offline test suite:

```bash
uv run pytest
```

Launch the server in MCP Inspector (requires Node.js / `npx`):

```bash
uv sync --frozen
npx @modelcontextprotocol/inspector .venv/Scripts/fx-comparator-mcp.exe
```

On macOS or Linux, point Inspector at `.venv/bin/fx-comparator-mcp` instead. A
scriptable headless check uses Inspector's CLI mode, for example:

```bash
npx @modelcontextprotocol/inspector --cli .venv/Scripts/fx-comparator-mcp.exe --method tools/list
```

The documented development loop is: `uv sync --frozen`, `uv run pytest`, then the Inspector
command above to inspect resources and tools manually. The walking skeleton was verified once
through the Inspector CLI (`resources/list`, `resources/read` and
`tools/call list_supported_options` all returned the expected payloads).
