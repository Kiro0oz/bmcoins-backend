"""Unit and integration tests for POST /api/v1/cart/quote/ and PriceLock lifecycle."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import Category, PriceTier, Product, ProductStatusChoices
from apps.orders.models import PriceLock
from apps.orders.services.quote import cleanup_expired_price_locks
from apps.pricing.models import PricingConfig, SpotPrice

FORBIDDEN_PRIVATE_KEYS = {
    "globalMarkupPercent",
    "premiumFixed",
    "premiumPercent",
    "meltValue",
    "commissionApplied",
}


class CartQuoteApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.config = PricingConfig.get_solo()
        self.config.price_lock_minutes = 10
        self.config.global_markup_percent = Decimal("0.00")
        self.config.save()

        SpotPrice.objects.create(
            metal="XAG",
            raw_price_usd_oz=Decimal("32.0000"),
            price_usd_oz=Decimal("32.0000"),
            provider="test",
        )

        self.root = Category.objects.create(name="Silver Coins", is_active=True)
        self.inactive_root = Category.objects.create(name="Hidden Root", is_active=False)

        self.eagle = Product.objects.create(
            category=self.root,
            name="1 oz American Silver Eagle",
            short_name="1 oz American Silver Eagle",
            weight=Decimal("1.0000"),
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("6.00"),
            stock=100,
            status=ProductStatusChoices.IN_STOCK,
        )
        PriceTier.objects.create(
            product=self.eagle, min_qty=1, max_qty=19, premium_fixed=Decimal("6.00")
        )
        PriceTier.objects.create(
            product=self.eagle, min_qty=20, max_qty=None, premium_fixed=Decimal("5.50")
        )
        self.pre_order = Product.objects.create(
            category=self.root,
            name="Pre-Order Bar",
            weight=Decimal("10.0000"),
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("14.00"),
            stock=0,
            status=ProductStatusChoices.PRE_ORDER,
        )
        self.oos = Product.objects.create(
            category=self.root,
            name="Out of Stock Coin",
            weight=Decimal("1.0000"),
            status=ProductStatusChoices.OUT_OF_STOCK,
            stock=0,
        )
        self.coming_soon = Product.objects.create(
            category=self.root,
            name="Coming Soon Proof",
            weight=Decimal("1.0000"),
            status=ProductStatusChoices.COMING_SOON,
            stock=0,
        )
        self.hidden_prod = Product.objects.create(
            category=self.inactive_root,
            name="Hidden Coin",
            weight=Decimal("1.0000"),
            status=ProductStatusChoices.IN_STOCK,
            stock=50,
        )

    def test_valid_quote_merges_duplicates_applies_tier_and_hides_commissions(self):
        # 12 + 8 = 20 -> triggers 20+ tier ($31.97 + $5.50 = $37.47)
        resp = self.client.post(
            "/api/v1/cart/quote/",
            data={
                "items": [
                    {"productId": str(self.eagle.id), "quantity": 12},
                    {"productId": str(self.eagle.id), "quantity": 8},
                    {"productId": str(self.pre_order.id), "quantity": 1},
                ]
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Cache-Control"], "no-store")
        data = resp.json()

        self.assertEqual(data["lockDurationSeconds"], 600)
        self.assertEqual(data["spotPriceUsdOz"], 32.0)
        self.assertEqual(len(data["items"]), 2)

        eagle_item = data["items"][0]
        self.assertEqual(eagle_item["quantity"], 20)
        self.assertEqual(eagle_item["unitPrice"], 37.47)
        self.assertEqual(eagle_item["tierLabel"], "20+")
        self.assertEqual(eagle_item["lineTotal"], 749.4)

        # Pre-order with stock=0 is allowed: 319.68 + 14.00 = 333.68
        pre_item = data["items"][1]
        self.assertEqual(pre_item["unitPrice"], 333.68)
        self.assertEqual(data["subtotalUsd"], 1083.08)

        # Zero private keys leaked
        self.assertFalse(FORBIDDEN_PRIVATE_KEYS & set(data.keys()))
        for item in data["items"]:
            self.assertFalse(FORBIDDEN_PRIVATE_KEYS & set(item.keys()))

        # Persisted PriceLock contains internal snapshot
        lock = PriceLock.objects.get(token=data["lockToken"])
        self.assertEqual(lock.subtotal_usd, Decimal("1083.08"))
        self.assertFalse(lock.is_used)
        self.assertIn("melt_value", lock.items_snapshot[0])

    def test_rejects_out_of_stock_coming_soon_inactive_and_stock_shortfall(self):
        for bad_prod in (self.oos, self.coming_soon):
            resp = self.client.post(
                "/api/v1/cart/quote/",
                data={"items": [{"productId": str(bad_prod.id), "quantity": 1}]},
                format="json",
            )
            self.assertEqual(resp.status_code, 400)
            self.assertEqual(resp.json()["error"]["code"], "PRODUCT_NOT_ORDERABLE")

        r_hidden = self.client.post(
            "/api/v1/cart/quote/",
            data={"items": [{"productId": str(self.hidden_prod.id), "quantity": 1}]},
            format="json",
        )
        self.assertEqual(r_hidden.status_code, 400)
        self.assertEqual(r_hidden.json()["error"]["code"], "PRODUCT_UNAVAILABLE")

        r_short = self.client.post(
            "/api/v1/cart/quote/",
            data={"items": [{"productId": str(self.eagle.id), "quantity": 150}]},
            format="json",
        )
        self.assertEqual(r_short.status_code, 400)
        self.assertEqual(r_short.json()["error"]["code"], "INSUFFICIENT_STOCK")
        self.assertEqual(r_short.json()["error"]["details"]["availableStock"], 100)

    def test_frozen_blocking_setting_returns_503(self):
        self.config.is_frozen = True
        self.config.allow_orders_during_freeze = False
        self.config.save()

        resp = self.client.post(
            "/api/v1/cart/quote/",
            data={"items": [{"productId": str(self.eagle.id), "quantity": 1}]},
            format="json",
        )
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json()["error"]["code"], "PRICING_FROZEN")

    def test_cleanup_expired_price_locks(self):
        old_unused = PriceLock.objects.create(
            spot_price_usd_oz=Decimal("32.0000"),
            subtotal_usd=Decimal("10.00"),
            expires_at=timezone.now() - timedelta(days=10),
            is_used=False,
        )
        old_used = PriceLock.objects.create(
            spot_price_usd_oz=Decimal("32.0000"),
            subtotal_usd=Decimal("10.00"),
            expires_at=timezone.now() - timedelta(days=10),
            is_used=True,
        )
        recent = PriceLock.objects.create(
            spot_price_usd_oz=Decimal("32.0000"),
            subtotal_usd=Decimal("10.00"),
            expires_at=timezone.now() + timedelta(minutes=10),
            is_used=False,
        )

        deleted = cleanup_expired_price_locks(days=7)
        self.assertEqual(deleted, 1)
        self.assertFalse(PriceLock.objects.filter(pk=old_unused.pk).exists())
        self.assertTrue(PriceLock.objects.filter(pk=old_used.pk).exists())
        self.assertTrue(PriceLock.objects.filter(pk=recent.pk).exists())
