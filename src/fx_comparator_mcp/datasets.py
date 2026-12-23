"""Dataset loading and validation.

Datasets are JSON files shipped inside the package. Loading is deterministic, offline and
fails loudly with a Pydantic ``ValidationError`` if a record is malformed.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .models import ChannelsDataset, CurrenciesDataset, MidMarketRates

DATA_DIR = Path(__file__).resolve().parent / "data"


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_currencies(path: Path | None = None) -> CurrenciesDataset:
    target = path if path is not None else DATA_DIR / "currencies.json"
    return CurrenciesDataset.model_validate(_read_json(target))


def load_mid_market_rates(path: Path | None = None) -> MidMarketRates:
    target = path if path is not None else DATA_DIR / "mid_market_rates.json"
    return MidMarketRates.model_validate(_read_json(target))


def load_channels(path: Path | None = None) -> ChannelsDataset:
    target = path if path is not None else DATA_DIR / "channels.json"
    return ChannelsDataset.model_validate(_read_json(target))


@lru_cache(maxsize=1)
def get_currencies() -> CurrenciesDataset:
    """Return the packaged currency dataset (cached)."""

    return load_currencies()


@lru_cache(maxsize=1)
def get_mid_market_rates() -> MidMarketRates:
    """Return the packaged mid-market rate dataset (cached)."""

    return load_mid_market_rates()


@lru_cache(maxsize=1)
def get_channels() -> ChannelsDataset:
    """Return the packaged channel fee dataset (cached)."""

    return load_channels()


def clear_dataset_cache() -> None:
    """Clear cached datasets (used by tests that need a fresh load)."""

    get_currencies.cache_clear()
    get_mid_market_rates.cache_clear()
    get_channels.cache_clear()
