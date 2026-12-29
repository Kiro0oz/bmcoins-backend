"""Unit tests for free OTC silver spot provider adapters."""
from decimal import Decimal
from unittest.mock import MagicMock, patch

import requests
from django.test import SimpleTestCase

from apps.pricing.providers import (
    GoldApiProvider,
    GoldPriceOrgProvider,
    ManualOverrideProvider,
    SpotProviderError,
    YahooFinanceSilverProvider,
    get_provider,
)


def _mock_response(payload, status_code=200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


class SpotProviderAdapterTests(SimpleTestCase):
    def test_goldprice_org_parses_xag_and_previous_close(self):
        payload = {
            "items": [
                {"curr": "USD", "xagPrice": 32.145, "xagClose": 31.72, "chgXag": 0.425}
            ]
        }
        with patch("apps.pricing.providers.goldprice_org.requests.get", return_value=_mock_response(payload)):
            quote = GoldPriceOrgProvider().fetch_silver_spot()
        self.assertEqual(quote.metal, "XAG")
        self.assertEqual(quote.price_usd_oz, Decimal("32.1450"))
        self.assertEqual(quote.previous_close, Decimal("31.7200"))
        self.assertEqual(quote.provider_key, "goldprice_org")

    def test_goldprice_org_handles_network_error(self):
        with patch(
            "apps.pricing.providers.goldprice_org.requests.get",
            side_effect=requests.Timeout("timed out"),
        ):
            with self.assertRaises(SpotProviderError):
                GoldPriceOrgProvider().fetch_silver_spot()

    def test_gold_api_parses_price(self):
        payload = {"symbol": "XAG", "price": 32.18, "currency": "USD"}
        with patch("apps.pricing.providers.gold_api.requests.get", return_value=_mock_response(payload)):
            quote = GoldApiProvider().fetch_silver_spot()
        self.assertEqual(quote.price_usd_oz, Decimal("32.1800"))
        self.assertIsNone(quote.previous_close)

    def test_yahoo_finance_parses_chart_meta(self):
        payload = {
            "chart": {
                "result": [
                    {"meta": {"regularMarketPrice": 32.45, "previousClose": 31.9}}
                ]
            }
        }
        with patch("apps.pricing.providers.yahoo_finance.requests.get", return_value=_mock_response(payload)):
            quote = YahooFinanceSilverProvider().fetch_silver_spot()
        self.assertEqual(quote.price_usd_oz, Decimal("32.4500"))
        self.assertEqual(quote.previous_close, Decimal("31.9000"))

    def test_manual_override_provider_and_unknown_key(self):
        quote = ManualOverrideProvider(override_price_usd=Decimal("33.50")).fetch_silver_spot()
        self.assertEqual(quote.price_usd_oz, Decimal("33.5000"))

        with self.assertRaises(SpotProviderError):
            ManualOverrideProvider(override_price_usd=None).fetch_silver_spot()

        with self.assertRaises(SpotProviderError):
            get_provider("metals_live_defunct")
