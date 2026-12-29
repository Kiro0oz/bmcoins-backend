"""Base contract and helpers for live silver spot price provider adapters."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

DEFAULT_TIMEOUT = (3, 5)  # (connect_timeout, read_timeout) seconds
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}
SPOT_QUANT = Decimal("0.0001")


class SpotProviderError(Exception):
    """Raised when a spot provider cannot return a valid quote."""


@dataclass(frozen=True)
class SpotQuote:
    metal: str
    price_usd_oz: Decimal
    previous_close: Decimal | None
    provider_key: str
    provider_name: str
    fetched_at: datetime
    raw_payload: dict = field(default_factory=dict)


def to_decimal(raw_val, field_name: str = "price") -> Decimal:
    """Convert raw JSON numeric/string values safely to 4dp Decimal (never float math)."""
    if raw_val is None or isinstance(raw_val, bool):
        raise SpotProviderError(f"Missing numeric value for '{field_name}'.")
    try:
        return Decimal(str(raw_val)).quantize(SPOT_QUANT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise SpotProviderError(f"Invalid numeric value for '{field_name}': {raw_val!r}") from exc


def to_optional_decimal(raw_val) -> Decimal | None:
    if raw_val is None or isinstance(raw_val, bool) or str(raw_val).strip() == "":
        return None
    try:
        val = Decimal(str(raw_val)).quantize(SPOT_QUANT, rounding=ROUND_HALF_UP)
        return val if val > 0 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


class BaseSpotProvider(ABC):
    """Unified adapter interface allowing zero-refactor provider swaps."""

    key: str = ""
    name: str = ""

    @abstractmethod
    def fetch_silver_spot(self) -> SpotQuote:
        """Fetch the latest XAG/USD quote per 1 Troy Ounce."""
