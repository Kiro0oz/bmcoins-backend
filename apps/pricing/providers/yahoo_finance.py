"""Emergency fallback #2 adapter: Yahoo Finance COMEX Silver Futures (SI=F)."""
from datetime import datetime, timezone

import requests

from .base import (
    DEFAULT_HEADERS,
    DEFAULT_TIMEOUT,
    BaseSpotProvider,
    SpotProviderError,
    SpotQuote,
    to_decimal,
    to_optional_decimal,
)


class YahooFinanceSilverProvider(BaseSpotProvider):
    key = "yahoo_finance"
    name = "Yahoo Finance (SI=F Fallback)"
    endpoint = "https://query1.finance.yahoo.com/v8/finance/chart/SI=F"

    def fetch_silver_spot(self) -> SpotQuote:
        try:
            response = requests.get(
                self.endpoint,
                headers=DEFAULT_HEADERS,
                timeout=DEFAULT_TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise SpotProviderError(f"{self.name} fetch failed: {exc}") from exc

        try:
            meta = payload["chart"]["result"][0]["meta"]
        except (KeyError, IndexError, TypeError) as exc:
            raise SpotProviderError(f"{self.name} returned malformed chart response.") from exc

        price = to_decimal(meta.get("regularMarketPrice"), "regularMarketPrice")
        previous_close = to_optional_decimal(
            meta.get("previousClose") or meta.get("chartPreviousClose")
        )
        return SpotQuote(
            metal="XAG",
            price_usd_oz=price,
            previous_close=previous_close,
            provider_key=self.key,
            provider_name=self.name,
            fetched_at=datetime.now(timezone.utc),
            raw_payload=meta,
        )
