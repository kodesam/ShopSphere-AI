"""Static, approximate exchange rates (EUR per 1 unit). Good enough to compare offers, not to pay with.

Override at runtime with FX_RATES_JSON, e.g. '{"INR": 0.0108, "USD": 0.93}'.
"""

import json
import os

BASE_CURRENCY = "EUR"

_DEFAULT_EUR_PER_UNIT = {
    "EUR": 1.0,
    "USD": 0.92,
    "GBP": 1.17,
    "INR": 0.0105,
    "AED": 0.25,
    "CAD": 0.68,
    "AUD": 0.61,
}


def rates() -> dict[str, float]:
    table = dict(_DEFAULT_EUR_PER_UNIT)
    try:
        table.update({k.upper(): float(v) for k, v in json.loads(os.environ.get("FX_RATES_JSON", "{}")).items()})
    except (ValueError, TypeError, AttributeError):
        pass
    return table


def to_eur(amount: float, currency: str) -> float | None:
    rate = rates().get((currency or "").upper())
    return round(amount * rate, 2) if rate else None


def convert(amount: float, source: str, target: str) -> float | None:
    if source.upper() == target.upper():
        return round(amount, 2)
    in_eur = to_eur(amount, source)
    rate = rates().get(target.upper())
    return round(in_eur / rate, 2) if in_eur is not None and rate else None
