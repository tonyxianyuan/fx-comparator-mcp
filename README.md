# fx-comparator-mcp

An MCP (Model Context Protocol) server for comparing the real cost of cross-border money transfers: mid-market FX conversion, fixed fees, intermediary fees, tiered percentage fees and hidden FX spreads across several channels.

The LLM only extracts intent (amount, currencies, maximum acceptable delivery days) from natural language; every number is computed deterministically in Python with `decimal.Decimal`. The server is stateless and read-only.

> **Disclaimer**: This is an undergraduate fintech coursework project, open source for learning and exchange only. It is not a quote, financial advice, or an offer to exchange currency. Exchange rates are public reference rates captured at a stated timestamp; channel fees, spreads and delivery times are manually maintained simulated values and may differ from real pricing. Channel names and trademarks belong to their respective owners and are used nominatively for comparison only, implying no affiliation or endorsement.

The full specification lives in this repository's issue tracker (see the `ready-for-agent` label).
