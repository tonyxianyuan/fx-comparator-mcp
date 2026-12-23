"""Stateless, self-healing input validation for the MCP tool surface.

Every business validation failure is expressed as a :class:`ValidationIssue` and returned
to the caller as a structured ``validation_error`` envelope (never raised across MCP).
The issue always carries the offending field, the received value, a human message, valid
options, and a retry instruction with a deterministic corrected call or candidate calls.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any

from fx_comparator_mcp.models import (
    ChannelRecord,
    ChannelsDataset,
    CurrenciesDataset,
    CurrencyRecord,
)

MAX_AMOUNT = Decimal("1000000000")
MAX_DELIVERY_DAYS = 365
VALID_CALC_MODES: tuple[str, ...] = ("send", "receive")
_AMOUNT_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$")
_INTEGER_TEXT_RE = re.compile(r"^[+-]?\d+$")

ESCALATION_HINT = (
    "If a retry also returns validation_error, stop retrying and ask the user to choose "
    "from valid_options."
)


class ErrorCode(StrEnum):
    """Closed enum of business validation error codes."""

    INVALID_CURRENCY = "INVALID_CURRENCY"
    AMBIGUOUS_CURRENCY = "AMBIGUOUS_CURRENCY"
    INVALID_CHANNEL = "INVALID_CHANNEL"
    INVALID_AMOUNT = "INVALID_AMOUNT"
    SAME_CURRENCY = "SAME_CURRENCY"
    INVALID_CALC_MODE = "INVALID_CALC_MODE"
    INVALID_DELIVERY_DAYS = "INVALID_DELIVERY_DAYS"


@dataclass(frozen=True)
class ValidationIssue:
    error_code: ErrorCode
    field: str
    received: Any
    message: str
    valid_options: list[Any]
    retry_instruction: dict[str, Any]

    def to_envelope(self) -> dict[str, Any]:
        return {
            "status": "validation_error",
            "error_code": self.error_code.value,
            "field": self.field,
            "received": self.received,
            "message": self.message,
            "valid_options": self.valid_options,
            "retry_instruction": self.retry_instruction,
        }


class ToolValidationError(Exception):
    """Internal control-flow exception converted to a validation envelope by the server."""

    def __init__(self, issue: ValidationIssue) -> None:
        super().__init__(issue.message)
        self.issue = issue


def _decimal_str(value: Decimal) -> str:
    return format(value, "f")


def currency_option(currency: CurrencyRecord) -> dict[str, Any]:
    return {
        "code": currency.code,
        "chinese_name": currency.chinese_name,
        "symbols": list(currency.symbols),
        "minor_unit": _decimal_str(currency.minor_unit),
        "aliases": list(currency.aliases),
    }


def channel_option(channel: ChannelRecord) -> dict[str, Any]:
    return {
        "id": channel.id,
        "display_name": channel.display_name,
        "category": channel.category,
        "delivery_days_min": channel.delivery_days_min,
        "delivery_days_max": channel.delivery_days_max,
    }


def _call(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {"tool": tool_name, "arguments": dict(arguments)}


def _retry_instruction(
    *,
    action: str,
    message: str,
    corrected_call: dict[str, Any] | None = None,
    alternative_calls: list[dict[str, Any]] | None = None,
    clarification_question: str | None = None,
) -> dict[str, Any]:
    return {
        "action": action,
        "message": message,
        "corrected_call": corrected_call,
        "alternative_calls": alternative_calls or [],
        "clarification_question": clarification_question,
    }


def _currency_lookup(dataset: CurrenciesDataset) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for currency in dataset.currencies:
        for key in [
            currency.code,
            currency.chinese_name,
            *currency.symbols,
            *currency.aliases,
        ]:
            lookup[key] = currency.code
    return lookup


def resolve_currency(
    raw: Any,
    field: str,
    dataset: CurrenciesDataset,
    *,
    tool_name: str,
    arguments: dict[str, Any],
) -> str:
    """Resolve a currency code, Chinese name, alias or unambiguous symbol to its ISO code."""

    options = [currency_option(currency) for currency in dataset.currencies]
    codes = [currency.code for currency in dataset.currencies]

    if not isinstance(raw, str):
        alternatives = [_call(tool_name, {**arguments, field: code}) for code in codes]
        raise ToolValidationError(
            ValidationIssue(
                error_code=ErrorCode.INVALID_CURRENCY,
                field=field,
                received=raw,
                message=(
                    f"{field} must be a string currency code or alias; received {raw!r}. "
                    f"Supported codes: {', '.join(codes)}."
                ),
                valid_options=options,
                retry_instruction=_retry_instruction(
                    action="ask_user",
                    message=(
                        f"Ask the user which currency they mean and use one of alternative_calls. "
                        f"{ESCALATION_HINT}"
                    ),
                    alternative_calls=alternatives,
                    clarification_question=f"Which currency should {field} be?",
                ),
            )
        )

    trimmed = raw.strip()
    lookup = _currency_lookup(dataset)
    if trimmed in lookup:
        return lookup[trimmed]

    ambiguous = {entry.symbol: entry for entry in dataset.ambiguous_symbols}
    if trimmed in ambiguous:
        entry = ambiguous[trimmed]
        candidates = [dataset.currency(code) for code in entry.candidate_codes]
        candidate_options = [currency_option(currency) for currency in candidates]
        candidate_alternatives = [
            _call(tool_name, {**arguments, field: code}) for code in entry.candidate_codes
        ]
        labels = ", ".join(
            f"{currency.code} ({currency.chinese_name})" for currency in candidates
        )
        raise ToolValidationError(
            ValidationIssue(
                error_code=ErrorCode.AMBIGUOUS_CURRENCY,
                field=field,
                received=raw,
                message=(
                    f"Ambiguous currency symbol {trimmed!r} for {field}: it could mean {labels}. "
                    "The symbol is never guessed; ask the user to choose an explicit code."
                ),
                valid_options=candidate_options,
                retry_instruction=_retry_instruction(
                    action="ask_user",
                    message=(
                        f"Ask the user to choose one of {labels}, then call the tool with that "
                        f"code using the matching entry in alternative_calls. {ESCALATION_HINT}"
                    ),
                    alternative_calls=candidate_alternatives,
                    clarification_question=(
                        f"Which currency did you mean by {trimmed!r}: {labels}?"
                    ),
                ),
            )
        )

    # Deterministic repair: lowercase/mixed-case three-letter code (e.g. "usd" -> "USD").
    if len(trimmed) == 3 and trimmed.upper() in codes and trimmed != trimmed.upper():
        corrected = trimmed.upper()
        raise ToolValidationError(
            ValidationIssue(
                error_code=ErrorCode.INVALID_CURRENCY,
                field=field,
                received=raw,
                message=(
                    f"Currency codes are strict three-letter uppercase codes; {raw!r} should be "
                    f"{corrected!r}."
                ),
                valid_options=options,
                retry_instruction=_retry_instruction(
                    action="retry",
                    message=(
                        f"Retry once with corrected_call (use uppercase code {corrected!r}). "
                        f"{ESCALATION_HINT}"
                    ),
                    corrected_call=_call(tool_name, {**arguments, field: corrected}),
                ),
            )
        )

    labels = ", ".join(f"{c.code} ({c.chinese_name})" for c in dataset.currencies)
    alternatives = [_call(tool_name, {**arguments, field: code}) for code in codes]
    raise ToolValidationError(
        ValidationIssue(
            error_code=ErrorCode.INVALID_CURRENCY,
            field=field,
            received=raw,
            message=(
                f"Unknown currency {raw!r} for {field}. Supported codes: {labels}."
            ),
            valid_options=options,
            retry_instruction=_retry_instruction(
                action="ask_user",
                message=(
                    f"Ask the user which currency they mean from valid_options, then use the "
                    f"matching entry in alternative_calls. {ESCALATION_HINT}"
                ),
                alternative_calls=alternatives,
                clarification_question=f"Which currency should {field} be? Options: {labels}.",
            ),
        )
    )


def resolve_channel(
    raw: Any,
    field: str,
    dataset: ChannelsDataset,
    *,
    tool_name: str,
    arguments: dict[str, Any],
) -> str:
    """Resolve a channel id to one of the modelled channels."""

    options = [channel_option(channel) for channel in dataset.channels]
    ids = [channel.id for channel in dataset.channels]
    if isinstance(raw, str):
        trimmed = raw.strip()
        if trimmed in ids:
            return trimmed
        if trimmed.lower() in ids and trimmed != trimmed.lower():
            corrected = trimmed.lower()
            raise ToolValidationError(
                ValidationIssue(
                    error_code=ErrorCode.INVALID_CHANNEL,
                    field=field,
                    received=raw,
                    message=(
                        f"Channel ids are lowercase snake_case; {raw!r} should be {corrected!r}."
                    ),
                    valid_options=options,
                    retry_instruction=_retry_instruction(
                        action="retry",
                        message=(
                            f"Retry once with corrected_call (use channel id {corrected!r}). "
                            f"{ESCALATION_HINT}"
                        ),
                        corrected_call=_call(tool_name, {**arguments, field: corrected}),
                    ),
                )
            )

    alternatives = [_call(tool_name, {**arguments, field: channel_id}) for channel_id in ids]
    raise ToolValidationError(
        ValidationIssue(
            error_code=ErrorCode.INVALID_CHANNEL,
            field=field,
            received=raw,
            message=(
                f"Unknown channel {raw!r}. Supported channel ids: {', '.join(ids)} "
                "(credit_card is modelled as a zero-day non-delivery card channel)."
            ),
            valid_options=options,
            retry_instruction=_retry_instruction(
                action="ask_user",
                message=(
                    "Tell the user this channel is not modelled and show valid_options; if they "
                    "choose another channel, use the matching entry in alternative_calls. "
                    f"{ESCALATION_HINT}"
                ),
                alternative_calls=alternatives,
                clarification_question=(
                    f"Channel {raw!r} is not modelled. Which supported channel should be used: "
                    f"{', '.join(ids)}?"
                ),
            ),
        )
    )


def _invalid_amount(
    *,
    field: str,
    received: Any,
    message: str,
    tool_name: str,
    arguments: dict[str, Any],
    clarification_question: str,
) -> ToolValidationError:
    # A corrected amount depends on the user's intent, so no guessed corrected_call is offered.
    return ToolValidationError(
        ValidationIssue(
            error_code=ErrorCode.INVALID_AMOUNT,
            field=field,
            received=received,
            message=message,
            valid_options=[],
            retry_instruction=_retry_instruction(
                action="ask_user",
                message=(
                    "Ask the user for a valid amount and call again; do not guess or round the "
                    f"amount silently. {ESCALATION_HINT}"
                ),
                clarification_question=clarification_question,
            ),
        )
    )


def resolve_amount(
    raw: Any,
    field: str,
    currency: CurrencyRecord,
    *,
    tool_name: str,
    arguments: dict[str, Any],
) -> Decimal:
    """Convert a JSON number or string through its decimal string form into a Decimal."""

    if isinstance(raw, bool) or raw is None or isinstance(raw, (list, dict)):
        raise _invalid_amount(
            field=field,
            received=raw,
            message=(
                f"{field} must be a JSON number or decimal string, not {type(raw).__name__}."
            ),
            tool_name=tool_name,
            arguments=arguments,
            clarification_question=f"What amount would you like to use ({currency.code})?",
        )
    if isinstance(raw, int):
        text = str(raw)
    elif isinstance(raw, float):
        if not math.isfinite(raw):
            raise _invalid_amount(
                field=field,
                received=raw,
                message=f"{field} must be finite; received {raw!r}.",
                tool_name=tool_name,
                arguments=arguments,
                clarification_question=f"What finite amount would you like to use ({currency.code})?",
            )
        text = str(raw)
    elif isinstance(raw, Decimal):
        text = str(raw)
    elif isinstance(raw, str):
        text = raw.strip()
    else:
        raise _invalid_amount(
            field=field,
            received=raw,
            message=f"{field} must be a JSON number or decimal string.",
            tool_name=tool_name,
            arguments=arguments,
            clarification_question=f"What amount would you like to use ({currency.code})?",
        )

    if not _AMOUNT_RE.fullmatch(text):
        raise _invalid_amount(
            field=field,
            received=raw,
            message=(
                f"Malformed {field} {raw!r}: use plain digits with an optional decimal point "
                "(for example 5000 or 1234.56); no currency symbols, commas or exponents."
            ),
            tool_name=tool_name,
            arguments=arguments,
            clarification_question=f"What numeric amount would you like to use ({currency.code})?",
        )

    value = Decimal(text)
    if not value.is_finite():
        raise _invalid_amount(
            field=field,
            received=raw,
            message=f"{field} must be finite; received {raw!r}.",
            tool_name=tool_name,
            arguments=arguments,
            clarification_question=f"What finite amount would you like to use ({currency.code})?",
        )
    if value <= 0:
        raise _invalid_amount(
            field=field,
            received=raw,
            message=f"{field} must be greater than zero; received {raw!r}.",
            tool_name=tool_name,
            arguments=arguments,
            clarification_question=f"What positive amount would you like to use ({currency.code})?",
        )
    if value > MAX_AMOUNT:
        raise _invalid_amount(
            field=field,
            received=raw,
            message=(
                f"{field} exceeds the maximum supported amount of "
                f"{_decimal_str(MAX_AMOUNT)} {currency.code}."
            ),
            tool_name=tool_name,
            arguments=arguments,
            clarification_question=(
                f"The amount is above the supported limit of {_decimal_str(MAX_AMOUNT)} "
                f"{currency.code}. What smaller amount would you like to use?"
            ),
        )

    minor_unit = int(currency.minor_unit)
    if "." in text:
        fractional_digits = len(text.split(".", 1)[1])
        if fractional_digits > minor_unit:
            raise _invalid_amount(
                field=field,
                received=raw,
                message=(
                    f"{currency.code} has {minor_unit} decimal place(s) (minor unit "
                    f"{_decimal_str(Decimal(1).scaleb(-minor_unit))}); {raw!r} has "
                    f"{fractional_digits} decimal places."
                ),
                tool_name=tool_name,
                arguments=arguments,
                clarification_question=(
                    f"{currency.code} amounts can have at most {minor_unit} decimal place(s). "
                    "What amount would you like?"
                ),
            )

    return value.quantize(Decimal(1).scaleb(-minor_unit), rounding=ROUND_HALF_UP)


def resolve_same_currency(
    source_code: str,
    target_code: str,
    raw_target: Any,
    dataset: CurrenciesDataset,
    *,
    tool_name: str,
    arguments: dict[str, Any],
) -> None:
    """Raise ``SAME_CURRENCY`` when source and target resolve to the same code."""

    if source_code != target_code:
        return
    alternatives_currencies = [
        currency for currency in dataset.currencies if currency.code != source_code
    ]
    options = [currency_option(currency) for currency in alternatives_currencies]
    alternative_calls = [
        _call(tool_name, {**arguments, "target_currency": currency.code})
        for currency in alternatives_currencies
    ]
    labels = ", ".join(f"{c.code} ({c.chinese_name})" for c in alternatives_currencies)
    raise ToolValidationError(
        ValidationIssue(
            error_code=ErrorCode.SAME_CURRENCY,
            field="target_currency",
            received=raw_target,
            message=(
                f"source_currency and target_currency both resolved to {source_code}; "
                "a same-currency transfer has no FX comparison."
            ),
            valid_options=options,
            retry_instruction=_retry_instruction(
                action="ask_user",
                message=(
                    f"Ask the user to choose a target currency different from {source_code}, "
                    f"then use the matching entry in alternative_calls. {ESCALATION_HINT}"
                ),
                alternative_calls=alternative_calls,
                clarification_question=(
                    f"Both currencies are {source_code}. Which different target currency "
                    f"should be used: {labels}?"
                ),
            ),
        )
    )


def resolve_calc_mode(
    raw: Any,
    field: str,
    *,
    tool_name: str,
    arguments: dict[str, Any],
) -> str:
    """Validate ``calc_mode`` (send by default, receive supported)."""

    if isinstance(raw, str):
        trimmed = raw.strip()
        if trimmed in VALID_CALC_MODES:
            return trimmed
        if trimmed.lower() in VALID_CALC_MODES:
            corrected = trimmed.lower()
            raise ToolValidationError(
                ValidationIssue(
                    error_code=ErrorCode.INVALID_CALC_MODE,
                    field=field,
                    received=raw,
                    message=(
                        f"calc_mode must be 'send' or 'receive' (lowercase); {raw!r} should be "
                        f"{corrected!r}."
                    ),
                    valid_options=list(VALID_CALC_MODES),
                    retry_instruction=_retry_instruction(
                        action="retry",
                        message=(
                            f"Retry once with corrected_call (calc_mode {corrected!r}). "
                            f"{ESCALATION_HINT}"
                        ),
                        corrected_call=_call(tool_name, {**arguments, field: corrected}),
                    ),
                )
            )

    alternatives = [
        _call(tool_name, {**arguments, field: mode}) for mode in VALID_CALC_MODES
    ]
    raise ToolValidationError(
        ValidationIssue(
            error_code=ErrorCode.INVALID_CALC_MODE,
            field=field,
            received=raw,
            message=(
                f"Unsupported calc_mode {raw!r}; expected 'send' (default: amount to send) or "
                "'receive' (amount the recipient must receive)."
            ),
            valid_options=list(VALID_CALC_MODES),
            retry_instruction=_retry_instruction(
                action="ask_user",
                message=(
                    "Choose 'send' or 'receive' and use the matching entry in "
                    f"alternative_calls. {ESCALATION_HINT}"
                ),
                alternative_calls=alternatives,
                clarification_question=(
                    "Should the amount be interpreted as the amount sent (send) or the amount "
                    "the recipient must receive (receive)?"
                ),
            ),
        )
    )


def resolve_delivery_days(
    raw: Any,
    field: str,
    *,
    tool_name: str,
    arguments: dict[str, Any],
) -> int | None:
    """Validate optional ``max_delivery_days`` as an integer in [0, MAX_DELIVERY_DAYS]."""

    if raw is None:
        return None
    valid = False
    value = 0
    if isinstance(raw, bool):
        valid = False
    elif isinstance(raw, int):
        valid = True
        value = raw
    elif isinstance(raw, float):
        valid = math.isfinite(raw) and raw.is_integer()
        value = int(raw) if valid else 0
    elif isinstance(raw, str):
        trimmed = raw.strip()
        if _INTEGER_TEXT_RE.fullmatch(trimmed):
            candidate = int(trimmed)
            if 0 <= candidate <= MAX_DELIVERY_DAYS:
                raise ToolValidationError(
                    ValidationIssue(
                        error_code=ErrorCode.INVALID_DELIVERY_DAYS,
                        field=field,
                        received=raw,
                        message=(
                            f"{field} must be a JSON integer, not a string; {raw!r} should be "
                            f"{candidate}."
                        ),
                        valid_options=[],
                        retry_instruction=_retry_instruction(
                            action="retry",
                            message=(
                                f"Retry once with corrected_call ({field}={candidate}). "
                                f"{ESCALATION_HINT}"
                            ),
                            corrected_call=_call(
                                tool_name, {**arguments, field: candidate}
                            ),
                        ),
                    )
                )

    if valid and 0 <= value <= MAX_DELIVERY_DAYS:
        return int(value)

    raise ToolValidationError(
        ValidationIssue(
            error_code=ErrorCode.INVALID_DELIVERY_DAYS,
            field=field,
            received=raw,
            message=(
                f"{field} must be an integer between 0 and {MAX_DELIVERY_DAYS} (or omitted "
                f"for no deadline); received {raw!r}."
            ),
            valid_options=[],
            retry_instruction=_retry_instruction(
                action="ask_user",
                message=(
                    f"Ask the user for a maximum delivery time in whole days between 0 and "
                    f"{MAX_DELIVERY_DAYS}, or omit it for no deadline. {ESCALATION_HINT}"
                ),
                clarification_question=(
                    "What is the maximum number of days the transfer may take (0-"
                    f"{MAX_DELIVERY_DAYS}), or should there be no deadline?"
                ),
            ),
        )
    )
