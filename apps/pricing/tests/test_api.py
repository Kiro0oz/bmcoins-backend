"""API tests for public spot current, live Total prices, history, caching, and privacy."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import Category, PriceTier, Product, ProductStatusChoices
from apps.pricing.models import (
    PricingConfig,
    SpotPrice,
    SpotPriceHistory,
    SpotResolutionChoices,
)

FORBIDDEN_PRIVATE_KEYS = {
    "globalMarkupPercent",
    "premiumFixed",
    "premiumPercent",
    "defaultPremiumFixed",
    "defaultPremiumPercent",
    "meltValue",
    "commissionApplied",
    "spotOffsetUsd",
    "rawPriceUsdOz",
}


def _collect_keys(obj) -> set[str]:
    found = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            found.add(k)
            found.update(_collect_keys(v))
    elif isinstance(obj, list):
        for item in obj:
            found.update(_collect_keys(item))
    return found


class PublicPricingApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.config = PricingConfig.get_solo()
        self.config.global_markup_percent = Decimal("2.00")
        self.config.spot_offset_usd = Decimal("0.1500")
        self.config.save()

        self.spot = SpotPrice.objects.create(
            metal="XAG",
            raw_price_usd_oz=Decimal("32.0000"),
            price_usd_oz=Decimal("32.1500"),
            previous_close=Decimal("31.7200"),
            open_24h=Decimal("31.7200"),
            high_24h=Decimal("32.3800"),
            low_24h=Decimal("31.5900"),
            change_usd=Decimal("0.4300"),
            change_percent=Decimal("1.3556"),
            provider="GoldPrice.org",
            cross_checked=True,
        )

        self.cat_parent = Category.objects.create(
            name="Silver Coins", default_premium_fixed=Decimal("5.50")
        )
        self.cat_hidden = Category.objects.create(name="Hidden", is_active=False)

        self.eagle = Product.objects.create(
            category=self.cat_parent,
            name="1 oz American Silver Eagle",
            weight=Decimal("1.0000"),
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("6.00"),
            status=ProductStatusChoices.IN_STOCK,
        )
        PriceTier.objects.create(
            product=self.eagle, min_qty=1, max_qty=19, premium_fixed=Decimal("6.00")
        )
        PriceTier.objects.create(
            product=self.eagle, min_qty=20, max_qty=None, premium_fixed=Decimal("5.50")
        )
        self.coming_soon = Product.objects.create(
            category=self.cat_parent,
            name="Upcoming Coin",
            weight=Decimal("1.0000"),
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("4.00"),
            status=ProductStatusChoices.COMING_SOON,
        )
        self.hidden_prod = Product.objects.create(
            category=self.cat_hidden,
            name="Hidden Coin",
            weight=Decimal("1.0000"),
            purity=Decimal("0.9990"),
        )

    def test_spot_current_contract_headers_and_privacy(self):
        resp = self.client.get("/api/v1/spot/current/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp["Cache-Control"],
            "public, max-age=15, s-maxage=15, stale-while-revalidate=15",
        )
        data = resp.json()
        self.assertEqual(
            set(data.keys()),
            {
                "metal",
                "priceUsdOz",
                "priceUsdGram",
                "priceUsdKg",
                "previousClose",
                "open24h",
                "high24h",
                "low24h",
                "changeUsd",
                "changePercent",
                "provider",
                "isFrozen",
                "updatedAt",
            },
        )
        self.assertEqual(data["priceUsdOz"], 32.15)
        self.assertFalse(FORBIDDEN_PRIVATE_KEYS & _collect_keys(data))

    def test_prices_live_totals_only_and_bounded_queries(self):
        with self.assertNumQueries(4):  # SpotPrice, PricingConfig, Products, prefetched Tiers
            resp = self.client.get("/api/v1/prices/live/")

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp["Cache-Control"],
            "public, max-age=15, s-maxage=15, stale-while-revalidate=15",
        )
        data = resp.json()
        self.assertFalse(FORBIDDEN_PRIVATE_KEYS & _collect_keys(data))

        products = data["products"]
        self.assertIn(str(self.eagle.id), products)
        self.assertIn(str(self.coming_soon.id), products)
        self.assertNotIn(str(self.hidden_prod.id), products)

        eagle_entry = products[str(self.eagle.id)]
        # Spot 32.15 * 0.999 = 32.11785 -> melt 32.12; + 6.00 = 38.12; * 1.02 = 38.8824 -> 38.88
        self.assertEqual(eagle_entry["unitPrice"], 38.88)
        self.assertTrue(eagle_entry["isOrderable"])
        self.assertEqual(len(eagle_entry["tiers"]), 2)
        self.assertEqual(set(eagle_entry["tiers"][0].keys()), {"minQty", "maxQty", "unitPrice"})

        soon_entry = products[str(self.coming_soon.id)]
        self.assertEqual(soon_entry["status"], "coming_soon")
        self.assertFalse(soon_entry["isOrderable"])

    def test_spot_history_ranges_and_invalid_range(self):
        now = timezone.now()
        SpotPriceHistory.objects.bulk_create(
            [
                SpotPriceHistory(
                    metal="XAG",
                    resolution=SpotResolutionChoices.ONE_MINUTE,
                    price_usd_oz=Decimal("32.1000"),
                    recorded_at=now - timedelta(hours=2),
                ),
                SpotPriceHistory(
                    metal="XAG",
                    resolution=SpotResolutionChoices.ONE_HOUR,
                    price_usd_oz=Decimal("31.9000"),
                    recorded_at=now - timedelta(days=3),
                ),
                SpotPriceHistory(
                    metal="XAG",
                    resolution=SpotResolutionChoices.ONE_DAY,
                    price_usd_oz=Decimal("28.5000"),
                    recorded_at=now - timedelta(days=120),
                ),
            ]
        )

        for r in ("24H", "1W", "1M", "1Y", "5Y"):
            resp = self.client.get(f"/api/v1/spot/history/?range={r}")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp["Cache-Control"], "public, max-age=60, s-maxage=60")
            body = resp.json()
            self.assertEqual(body["range"], r)
            self.assertEqual(body["metal"], "XAG")
            self.assertGreaterEqual(len(body["points"]), 1)
            self.assertEqual(set(body["points"][0].keys()), {"timestamp", "label", "price"})

        bad = self.client.get("/api/v1/spot/history/?range=10Y")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()["error"]["code"], "INVALID_RANGE")

    def test_spot_unavailable_returns_503(self):
        SpotPrice.objects.all().delete()
        resp = self.client.get("/api/v1/spot/current/")
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json()["error"]["code"], "SPOT_UNAVAILABLE")
