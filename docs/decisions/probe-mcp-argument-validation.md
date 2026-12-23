# Probe: MCP framework argument validation on the tool surface

- **Date**: 2026-12-23
- **SDK**: `mcp==2.4.1` (`MCPServer`, formerly FastMCP in mcp 1.x)
- **Method**: in-memory `mcp.Client` calls against `build_server()` with malformed arguments,
  inspecting the resulting `CallToolResult` / error text and the advertised JSON schema.

## Observations

| Tool parameter declaration | JSON input | What happens before the tool function runs |
| --- | --- | --- |
| `source_currency: str` | `123`, `["USD"]` | Rejected by MCPServer argument validation (`is_error=True`, "Input should be a valid string"). The validator is never reached. |
| `source_currency: str` | any string (`"美金"`, `"usd"`, `"¥"`, `"ABC"`) | Passes through unchanged; the string reaches the validator, which returns a structured `validation_error`. |
| `channel_id: str` | `"alipay"`, `"WISE"`, `123` | Invalid strings reach the validator. Non-string `123` is rejected by the framework before the function. |
| `calc_mode: str = "send"` | invalid string `"instant"` | Reaches the validator (`INVALID_CALC_MODE`). Non-string `123` is rejected by the framework. |
| `amount: int \| float \| str` | JSON `true` | **Danger:** pydantic lax coercion converted `true` to integer `1`, and the quote succeeded with amount `1`. This is unacceptable. |
| `amount: int \| float \| str` | `null`, `[1]`, `{...}` | Rejected by the framework before the function with `is_error=True`, so no business envelope was produced. |
| `amount: Any` | `true`, `null`, `[1]`, `{...}`, numbers, strings | All values reach the validator unchanged; `resolve_amount` returns a structured `INVALID_AMOUNT` envelope for invalid values (including booleans). Schema property `amount` becomes `{}` (any JSON value). |
| extra unknown argument (e.g. `foo=1`) | `{"foo": 1}` | Silently ignored by MCPServer; the tool runs with known arguments. |
| missing required argument | missing `source_currency` | Rejected by MCPServer before the tool function runs (`is_error=True`, "Field required"). |

## Layering decision

1. **Currency, channel and `calc_mode` parameters stay plain strings** (never `Literal` or
   `Enum`), so every semantically invalid string reaches the validator and can self-heal
   with `valid_options` and `corrected_call` / `alternative_calls`.
2. **`amount` is declared as `Any`** so booleans, `null`, lists and objects reach
   `resolve_amount` raw and receive a structured `INVALID_AMOUNT` envelope instead of
   being silently coerced (notably `true -> 1`) or producing a framework-level error.
   The validator still accepts JSON integers, decimal numbers (converted via `str(value)`)
   and strings, and the schema remains permissive with a documented validator contract.
3. **All business validation runs inside the tool handler** and is caught as
   `ToolValidationError`, returning a `validation_error` envelope with `is_error=False`
   (the MCP `CallToolResult` carries the JSON envelope; nothing raises).
4. **Structural argument errors remain framework-level**: wrong JSON types for the
   `str`-typed parameters and missing required arguments never reach the handler, so
   MCPServer returns its own validation error text with `is_error=True`. This is a
   protocol-level schema failure, not a business validation error, and is documented as a
   known boundary. All tool parameters that agents commonly get semantically wrong
   (currency aliases/symbols, unknown channels, amount formats, calc_mode, delivery days)
   do reach the validator.

## Tests encoding the probe

- `tests/test_validation_protocol.py::test_tool_schema_is_permissive_strings_for_currencies_and_channels`
- `tests/test_validation_protocol.py::test_invalid_amounts_return_structured_errors_through_mcp`
  (includes `true`, `null`, list and dict amounts)
- `tests/test_validation_protocol.py::test_structural_schema_errors_are_framework_level_not_business_envelopes`

## Reproduce

```bash
uv run pytest tests/test_validation_protocol.py -q
```
