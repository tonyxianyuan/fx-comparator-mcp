"""Shared constants for the FX comparator MCP server."""

from __future__ import annotations

SERVER_NAME = "fx-comparator-mcp"
SERVER_VERSION = "0.1.0"

SHORT_DISCLAIMER = (
    "Learning-project demo: fees are simulated, rates are dated public reference values, "
    "not a quote or financial advice; channel names are used nominatively only."
)

SERVER_INSTRUCTIONS = (
    "This read-only server compares the real cost of cross-border money transfers. "
    "As the calling agent, only extract intent from the user (amount, source currency, "
    "target currency, maximum acceptable delivery days). Never compute exchange rates, "
    "fees or spreads yourself: call the tools and report their numbers. Currency and "
    "channel arguments are plain strings; if a call returns status='validation_error', "
    "follow its retry_instruction once, and if it fails again, ask the user to choose "
    "from valid_options instead of looping."
)
