"""Tests that run the offline end-to-end demo script and guard against response drift."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEMO_SCRIPT = PROJECT_ROOT / "scripts" / "demo.py"


def _run_demo() -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(DEMO_SCRIPT)],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def test_demo_runs_offline_and_pins_canonical_flows() -> None:
    result = _run_demo()
    assert result.returncode == 0, result.stderr
    output = result.stdout
    expected_lines = [
        "ELIGIBLE #1 wise: net=804932 JPY, total_cost=23.99 USD, tier=0.45%",
        "ELIGIBLE #2 paypal_xoom: net=783765 JPY, total_cost=154.84 USD, tier=0.00%",
        "EXCLUDED bank_wire: TOO_SLOW",
        "exceeds the requested maximum of 3 day(s) by 2 day(s)",
        "EXCLUDED credit_card: DELIVERY_NOT_APPLICABLE",
        "SAVINGS: 21167 JPY",
        "BREAKDOWN: fixed=1.50 intermediary=0.00 percentage=22.49 (0.45%) hidden_fx_loss=0.00 "
        "total_cost=23.99 USD all_in=0.479800% effective_rate=160.98640000 net_target=804932 JPY",
        "Detail follow-up matches the comparison breakdown: yes",
        "error_code=AMBIGUOUS_CURRENCY field=target_currency",
        "CANDIDATES: JPY (日元), CNY (人民币)",
        "SELF-HEAL SUCCEEDED after one user clarification",
        "HEALED: source=USD target=JPY top=wise net=804932 JPY savings=21167 JPY",
        "SECOND FAILURE: agent stops retrying and does NOT apply another corrected call.",
        "AGENT ASKS USER: The target currency 'usd' was not accepted.",
        "ESCALATION COMPLETE: no further tool call was made.",
        "=== Demo complete: all assertions passed ===",
    ]
    for line in expected_lines:
        assert line in output, f"missing demo output line: {line!r}"


def test_demo_output_is_deterministic() -> None:
    first = _run_demo()
    second = _run_demo()
    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert first.stdout == second.stdout
