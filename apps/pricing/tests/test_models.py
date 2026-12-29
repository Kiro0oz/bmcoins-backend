"""Unit and integration tests for apps.pricing models, constraints, audit history, and config sync."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from apps.pricing.models import (
    PricingConfig,
    SpotPrice,
    SpotPriceHistory,
    SpotProviderChoices,
    SpotResolutionChoices,
)


class PricingConfigModelTests(TestCase):
    def test_singleton_defaults_and_audit_history(self):
        cfg = PricingConfig.get_solo()
        self.assertEqual(cfg.pk, 1)
        self.assertEqual(cfg.primary_provider, SpotProviderChoices.GOLDPRICE_ORG)
        self.assertEqual(cfg.fallback_provider, SpotProviderChoices.GOLD_API)
        self.assertEqual(cfg.tertiary_provider, SpotProviderChoices.YAHOO_FINANCE)
        self.assertTrue(cfg.enable_cross_check)
        self.assertEqual(cfg.cross_check_tolerance_percent, Decimal("1.00"))
        self.assertEqual(cfg.spot_offset_usd, Decimal("0.0000"))
        self.assertEqual(cfg.refresh_interval_seconds, 60)
        self.assertEqual(cfg.global_markup_percent, Decimal("0.00"))
        self.assertEqual(cfg.price_lock_minutes, 10)
        self.assertEqual(cfg.min_valid_spot_usd, Decimal("5.00"))
        self.assertEqual(cfg.max_valid_spot_usd, Decimal("500.00"))
        self.assertEqual(cfg.max_consecutive_failures, 5)
        self.assertFalse(cfg.is_frozen)
        self.assertTrue(cfg.allow_orders_during_freeze)
        self.assertEqual(cfg.history.count(), 1)

        cfg.spot_offset_usd = Decimal("0.1200")
        cfg.global_markup_percent = Decimal("1.50")
        cfg.save()

        self.assertEqual(cfg.history.count(), 2)
        latest = cfg.history.first()
        self.assertEqual(latest.spot_offset_usd, Decimal("0.1200"))
        self.assertEqual(latest.global_markup_percent, Decimal("1.50"))

    def test_singleton_cannot_be_deleted_or_duplicated(self):
        cfg = PricingConfig.get_solo()
        with self.assertRaises(ValidationError):
            cfg.delete()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PricingConfig.objects.bulk_create([PricingConfig(id=2)])

    def test_db_check_constraints(self):
        PricingConfig.get_solo()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PricingConfig.objects.filter(pk=1).update(refresh_interval_seconds=10)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PricingConfig.objects.filter(pk=1).update(price_lock_minutes=0)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PricingConfig.objects.filter(pk=1).update(price_lock_minutes=61)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PricingConfig.objects.filter(pk=1).update(
                    min_valid_spot_usd=Decimal("100.00"),
                    max_valid_spot_usd=Decimal("50.00"),
                )

    def test_manual_provider_requires_positive_override(self):
        cfg = PricingConfig.get_solo()
        cfg.primary_provider = SpotProviderChoices.MANUAL
        cfg.manual_spot_override_usd = None
        with self.assertRaises(ValidationError):
            cfg.full_clean()

        cfg.manual_spot_override_usd = Decimal("33.2500")
        cfg.full_clean()

    def test_store_config_endpoint_reads_dynamic_price_lock_minutes(self):
        cfg = PricingConfig.get_solo()
        cfg.price_lock_minutes = 15
        cfg.save()

        client = APIClient()
        resp = client.get("/api/v1/store/config/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["priceLockMinutes"], 15)


class SpotPriceModelTests(TestCase):
    def test_spot_price_decimal_precision_and_unique_metal(self):
        spot = SpotPrice.objects.create(
            metal="XAG",
            raw_price_usd_oz=Decimal("32.1450"),
            price_usd_oz=Decimal("32.2450"),
            previous_close=Decimal("31.7200"),
            change_usd=Decimal("0.5250"),
            change_percent=Decimal("1.6551"),
            provider="GoldPrice.org",
            cross_checked=True,
        )
        self.assertEqual(spot.price_usd_oz, Decimal("32.2450"))
        self.assertIsInstance(spot.price_usd_oz, Decimal)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SpotPrice.objects.create(
                    metal="XAG",
                    raw_price_usd_oz=Decimal("33.0000"),
                    price_usd_oz=Decimal("33.0000"),
                )

    def test_spot_price_history_valid_and_invalid_resolution(self):
        row = SpotPriceHistory.objects.create(
            metal="XAG",
            resolution=SpotResolutionChoices.ONE_MINUTE,
            price_usd_oz=Decimal("32.1400"),
            provider="GoldPrice.org",
        )
        self.assertEqual(row.resolution, "1m")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SpotPriceHistory.objects.create(
                    metal="XAG",
                    resolution="5m",
                    price_usd_oz=Decimal("32.1400"),
                )
