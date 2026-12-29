"""Secondary free OTC silver spot adapter: Gold-API.com (cross-check & fallback #1)."""
from datetime import datetime, timezone

import requests

from .base import (
    DEFAULT_HEADERS,
    DEFAULT_TIMEOUT,
    BaseSpotProvider,
    SpotProviderError,
    SpotQuote,
    to_decimal,
)


class GoldApiProvider(BaseSpotProvider):
    key = "gold_api"
    name = "Gold-API.com"
    endpoint = "https://api.gold-api.com/price/XAG"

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

        if not isinstance(payload, dict):
            raise SpotProviderError(f"{self.name} returned unexpected non-object payload.")

        price = to_decimal(payload.get("price"), "price")
        return SpotQuote(
            metal="XAG",
            price_usd_oz=price,
            previous_close=None,
            provider_key=self.key,
            provider_name=self.name,
            fetched_at=datetime.now(timezone.utc),
            raw_payload=payload,
        )
