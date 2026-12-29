"""Manual override adapter reading admin-entered spot price from PricingConfig."""
from datetime import datetime, timezone

from .base import BaseSpotProvider, SpotProviderError, SpotQuote, to_decimal


class ManualOverrideProvider(BaseSpotProvider):
    key = "manual"
    name = "Manual Override"

    def __init__(self, override_price_usd=None):
        self.override_price_usd = override_price_usd

    def fetch_silver_spot(self) -> SpotQuote:
        if self.override_price_usd is None:
            raise SpotProviderError("Manual override price is not configured.")
        price = to_decimal(self.override_price_usd, "manual_spot_override_usd")
        if price <= 0:
            raise SpotProviderError("Manual override price must be greater than zero.")
        return SpotQuote(
            metal="XAG",
            price_usd_oz=price,
            previous_close=None,
            provider_key=self.key,
            provider_name=self.name,
            fetched_at=datetime.now(timezone.utc),
            raw_payload={"manual_spot_override_usd": str(price)},
        )
