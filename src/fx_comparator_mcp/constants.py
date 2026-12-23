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
    "fees or spreads yourself: call compare_transfer_channels for comparisons and "
    "calculate_channel_detail for a single channel, and report their numbers. Currency, "
    "channel and calc_mode arguments are plain strings; if a call returns "
    "status='validation_error', never guess ambiguous symbols: either apply the retry "
    "instruction's corrected_call once, or ask the user to choose from valid_options using "
    "alternative_calls and clarification_question. If a retry also returns "
    "validation_error, stop and ask the user instead of looping."
)
