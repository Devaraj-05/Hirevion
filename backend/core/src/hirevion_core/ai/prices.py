"""The price book: what one call costs in USD, from list prices with named sources (ADR-0138).

A price is the vendor's own (`list`), an estimate for a vendor that publishes none (`estimate`,
marked in prices.yaml with where it comes from) or the deployment's own (`set`, `HV_AI_PRICES`).
A model with none is `unpriced`: its cost isn't known, and a careful guess, at the dearest rates
in the book, stands in for it where a budget is counted."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import yaml

if TYPE_CHECKING:
    from hirevion_core.ai.settings import AiSettings

PRICES_FILE = Path(__file__).with_name("prices.yaml")
_MILLION = Decimal(1_000_000)
_PRICE_FIELDS = (
    "input_per_million_tokens",
    "output_per_million_tokens",
    "per_minute",
    "per_thousand_characters",
)

# The mock profile calls nobody. Its tests give the mock models prices of their own.
_NOBODY_CALLED = "mock-"
_FREE: Mapping[str, Any] = {name: "0" for name in _PRICE_FIELDS}
Basis = Literal["list", "estimate", "set", "unpriced"]


@dataclass(frozen=True, slots=True)
class Cost:
    """What one call cost. `usd` is None when nobody knows, and `assumed_usd` is then what it
    counts for in a budget."""

    usd: Decimal | None
    basis: Basis
    version: str
    assumed_usd: Decimal | None = None


class PriceBook:
    def __init__(
        self,
        entries: Mapping[str, Mapping[str, Any]],
        *,
        services: Mapping[str, Mapping[str, Any]] | None = None,
        version: str = "test",
    ) -> None:
        self.entries = {model: dict(entry) for model, entry in entries.items()}
        self.services = {name: dict(entry) for name, entry in (services or {}).items()}
        self.version = version

    @classmethod
    def load(
        cls, path: Path = PRICES_FILE, *, own: Mapping[str, Mapping[str, Any]] | None = None
    ) -> PriceBook:
        """The shipped prices, with the deployment's `own` in their place."""
        document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        models = dict(document.get("models", {}))
        services = dict(document.get("services", {}))
        for name, prices in (own or {}).items():
            if ("usd" in prices) != (name in services):
                raise ValueError(f"HV_AI_PRICES: `usd` is for {', '.join(services)}, not a model")
            place = services if name in services else models
            place[name] = {**prices, "set": True}
        version = str(document.get("version", "unknown"))
        return cls(models, services=services, version=f"{version}+own" if own else version)

    @classmethod
    def of(cls, settings: AiSettings) -> PriceBook:
        """The book this deployment counts with."""
        return cls.load(own=settings.prices)

    @property
    def models(self) -> list[str]:
        return list(self.entries)

    def basis(self, model: str) -> Basis:
        return self._basis(self._prices(model, datetime.now(UTC).date()), self._entry(model))

    @staticmethod
    def _basis(prices: Mapping[str, Any] | None, entry: Mapping[str, Any] | None) -> Basis:
        if prices is None or entry is None:
            return "unpriced"
        return "set" if entry.get("set") else "estimate" if entry.get("estimated") else "list"

    def without_price(self, models: Iterable[str]) -> list[str]:
        """Those of `models` nobody gave a price."""
        return sorted({model for model in models if self.basis(model) == "unpriced"})

    def service(self, name: str) -> Decimal:
        """What a unit of a service besides AI costs, in USD."""
        return Decimal(str(self.services[name]["usd"]))

    def _entry(self, model: str) -> Mapping[str, Any] | None:
        if model in self.entries:
            return self.entries[model]
        for pattern, entry in self.entries.items():
            if "*" in pattern and fnmatchcase(model, pattern):
                return entry
        return _FREE if model.startswith(_NOBODY_CALLED) else None

    def _prices(self, model: str, on: date) -> Mapping[str, Any] | None:
        entry = self._entry(model)
        if entry is None or "periods" not in entry:
            return entry
        for period in entry["periods"]:
            until = period.get("until")
            if until is None or on <= until:
                return dict(period)
        return None

    def cost(
        self,
        model: str,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        seconds: Decimal | float = 0,
        characters: int = 0,
        on: date | None = None,
    ) -> Decimal | None:
        """USD for this usage, or `None` when the model has no known price."""
        prices = self._prices(model, on or datetime.now(UTC).date())
        if prices is None:
            return None
        return _worth(prices, input_tokens, output_tokens, seconds, characters)

    def price(
        self,
        model: str,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        seconds: Decimal | float = 0,
        characters: int = 0,
        on: date | None = None,
    ) -> Cost:
        """The cost of this usage with where its price comes from; never silently nothing."""
        prices = self._prices(model, on or datetime.now(UTC).date())
        basis = self._basis(prices, self._entry(model))
        if prices is None:
            assumed = _worth(self.dearest(), input_tokens, output_tokens, seconds, characters)
            return Cost(None, basis, self.version, assumed)
        usd = _worth(prices, input_tokens, output_tokens, seconds, characters)
        return Cost(usd, basis, self.version)

    def dearest(self) -> dict[str, Decimal]:
        """The highest of each rate in the book: what a call without a price counts for."""
        rates = [
            {name: _rate(prices, name) for name in _PRICE_FIELDS}
            for entry in self.entries.values()
            for prices in entry.get("periods", [entry])
        ]
        return {name: max((r[name] for r in rates), default=Decimal(0)) for name in _PRICE_FIELDS}


def _rate(prices: Mapping[str, Any], name: str) -> Decimal:
    return Decimal(str(prices.get(name, "0")))


def _worth(
    prices: Mapping[str, Any],
    input_tokens: int,
    output_tokens: int,
    seconds: Decimal | float,
    characters: int,
) -> Decimal:
    return (
        _rate(prices, "input_per_million_tokens") * input_tokens / _MILLION
        + _rate(prices, "output_per_million_tokens") * output_tokens / _MILLION
        + _rate(prices, "per_minute") * Decimal(str(seconds)) / 60
        + _rate(prices, "per_thousand_characters") * characters / 1000
    )
