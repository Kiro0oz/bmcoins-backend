"""Primary free OTC silver spot adapter: GoldPrice.org ASG JSON feed."""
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


class GoldPriceOrgProvider(BaseSpotProvider):
    key = "goldprice_org"
    name = "GoldPrice.org"
    endpoint = "https://data-asg.goldprice.org/dbXRates/USD"

    def fetch_silver_spot(self) -> SpotQuote:
        headers = {
            **DEFAULT_HEADERS,
            "Referer": "https://goldprice.org/",
            "Origin": "https://goldprice.org",
        }
        try:
            response = requests.get(
                self.endpoint,
                headers=headers,
                timeout=DEFAULT_TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise SpotProviderError(f"{self.name} fetch failed: {exc}") from exc

        items = payload.get("items") if isinstance(payload, dict) else None
        if not items or not isinstance(items, list):
            raise SpotProviderError(f"{self.name} returned unexpected payload (missing items).")

        row = items[0]
        price = to_decimal(row.get("xagPrice"), "xagPrice")
        previous_close = to_optional_decimal(row.get("xagClose"))
        if previous_close is None and row.get("chgXag") is not None:
            chg = to_decimal(row.get("chgXag"), "chgXag")
            candidate = price - chg
            if candidate > 0:
                previous_close = candidate

        return SpotQuote(
            metal="XAG",
            price_usd_oz=price,
            previous_close=previous_close,
            provider_key=self.key,
            provider_name=self.name,
            fetched_at=datetime.now(timezone.utc),
            raw_payload=row,
        )
