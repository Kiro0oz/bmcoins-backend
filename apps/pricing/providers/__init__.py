"""Spot provider registry and factory."""
from apps.pricing.models import SpotProviderChoices

from .base import BaseSpotProvider, SpotProviderError, SpotQuote
from .gold_api import GoldApiProvider
from .goldprice_org import GoldPriceOrgProvider
from .manual import ManualOverrideProvider
from .yahoo_finance import YahooFinanceSilverProvider

PROVIDER_CLASSES: dict[str, type[BaseSpotProvider]] = {
    SpotProviderChoices.GOLDPRICE_ORG: GoldPriceOrgProvider,
    SpotProviderChoices.GOLD_API: GoldApiProvider,
    SpotProviderChoices.YAHOO_FINANCE: YahooFinanceSilverProvider,
    SpotProviderChoices.MANUAL: ManualOverrideProvider,
}


def get_provider(provider_key: str, pricing_config=None) -> BaseSpotProvider:
    if provider_key == SpotProviderChoices.MANUAL:
        override = pricing_config.manual_spot_override_usd if pricing_config else None
        return ManualOverrideProvider(override_price_usd=override)
    cls = PROVIDER_CLASSES.get(provider_key)
    if cls is None:
        raise SpotProviderError(f"Unknown spot provider key: {provider_key!r}")
    return cls()


__all__ = [
    "BaseSpotProvider",
    "GoldApiProvider",
    "GoldPriceOrgProvider",
    "ManualOverrideProvider",
    "PROVIDER_CLASSES",
    "SpotProviderError",
    "SpotQuote",
    "YahooFinanceSilverProvider",
    "get_provider",
]
