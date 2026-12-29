"""Integration tests for dual-verified silver spot ingestion, failover, sanity guards, and auto-freeze."""
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from apps.pricing.models import PricingConfig, SpotPrice, SpotPriceHistory, SpotProviderChoices
from apps.pricing.providers import SpotProviderError, SpotQuote
from apps.pricing.services.ingestion import sync_silver_spot


def _quote(key: str, name: str, price: str, prev: str | None = None) -> SpotQuote:
    return SpotQuote(
        metal="XAG",
        price_usd_oz=Decimal(price),
        previous_close=Decimal(prev) if prev else None,
        provider_key=key,
        provider_name=name,
        fetched_at=datetime.now(timezone.utc),
    )


class SpotIngestionServiceTests(TestCase):
    def setUp(self):
        self.config = PricingConfig.get_solo()
        self.seed_spot = SpotPrice.objects.create(
            metal="XAG",
            raw_price_usd_oz=Decimal("32.0000"),
            price_usd_oz=Decimal("32.0000"),
            previous_close=Decimal("31.7000"),
            open_24h=Decimal("31.7000"),
            high_24h=Decimal("32.0000"),
            low_24h=Decimal("31.7000"),
            provider="seed",
        )

    def test_dual_verified_happy_path_and_offset(self):
        self.config.spot_offset_usd = Decimal("0.1000")
        self.config.save()

        def fake_fetch(provider_key, config):
            if provider_key == "goldprice_org":
                return _quote("goldprice_org", "GoldPrice.org", "32.1400", "31.7200"), None
            if provider_key == "gold_api":
                return _quote("gold_api", "Gold-API.com", "32.1800"), None
            return None, "unused"

        with patch("apps.pricing.services.ingestion._safe_fetch", side_effect=fake_fetch):
            res = sync_silver_spot()

        self.assertEqual(res.status, "updated")
        self.assertTrue(res.cross_checked)
        self.assertEqual(res.raw_price_usd_oz, Decimal("32.1400"))
        self.assertEqual(res.effective_price_usd_oz, Decimal("32.2400"))

        spot = SpotPrice.objects.get(metal="XAG")
        self.assertEqual(spot.price_usd_oz, Decimal("32.2400"))
        self.assertEqual(spot.raw_price_usd_oz, Decimal("32.1400"))
        self.assertEqual(spot.change_usd, Decimal("0.4200"))  # 32.14 - 31.72 (no offset distortion)
        self.assertTrue(spot.cross_checked)
        self.assertEqual(spot.consecutive_failures, 0)
        self.assertEqual(SpotPriceHistory.objects.filter(resolution="1m").count(), 1)

    def test_failover_primary_to_secondary_then_tertiary(self):
        def fake_primary_down(provider_key, config):
            if provider_key == "goldprice_org":
                return None, "timeout"
            if provider_key == "gold_api":
                return _quote("gold_api", "Gold-API.com", "32.2000"), None
            return None, "unused"

        with patch("apps.pricing.services.ingestion._safe_fetch", side_effect=fake_primary_down):
            res = sync_silver_spot()

        self.assertEqual(res.status, "updated")
        self.assertEqual(res.provider, "Gold-API.com")
        self.assertFalse(res.cross_checked)

        def fake_both_otc_down(provider_key, config):
            if provider_key == "yahoo_finance":
                return _quote("yahoo_finance", "Yahoo Finance (SI=F Fallback)", "32.3500", "31.9000"), None
            return None, "down"

        with patch("apps.pricing.services.ingestion._safe_fetch", side_effect=fake_both_otc_down):
            res2 = sync_silver_spot()

        self.assertEqual(res2.status, "updated")
        self.assertEqual(res2.provider, "Yahoo Finance (SI=F Fallback)")
        self.assertEqual(res2.effective_price_usd_oz, Decimal("32.3500"))

    def test_sanity_rejects_outlier_and_bad_bounds(self):
        def fake_spike(provider_key, config):
            if provider_key == "goldprice_org":
                return _quote("goldprice_org", "GoldPrice.org", "40.0000"), None  # +25% spike
            if provider_key == "gold_api":
                return _quote("gold_api", "Gold-API.com", "0.0000"), None  # invalid bound
            return None, "tertiary down"

        with patch("apps.pricing.services.ingestion._safe_fetch", side_effect=fake_spike):
            res = sync_silver_spot()

        self.assertEqual(res.status, "failed")
        spot = SpotPrice.objects.get(metal="XAG")
        self.assertEqual(spot.price_usd_oz, Decimal("32.0000"))  # untouched!
        self.assertEqual(spot.consecutive_failures, 1)
        self.assertEqual(SpotPriceHistory.objects.count(), 0)

    def test_divergence_picks_quote_closest_to_continuity(self):
        def fake_diverge(provider_key, config):
            if provider_key == "goldprice_org":
                return _quote("goldprice_org", "GoldPrice.org", "35.0000"), None  # far from 32
            if provider_key == "gold_api":
                return _quote("gold_api", "Gold-API.com", "32.0500"), None  # close to 32
            return None, "unused"

        with patch("apps.pricing.services.ingestion._safe_fetch", side_effect=fake_diverge):
            res = sync_silver_spot()

        self.assertEqual(res.status, "updated")
        self.assertFalse(res.cross_checked)
        self.assertEqual(res.provider, "Gold-API.com")
        self.assertEqual(res.effective_price_usd_oz, Decimal("32.0500"))

    def test_five_consecutive_failures_trigger_auto_freeze(self):
        def fake_all_down(provider_key, config):
            return None, "unreachable"

        with patch("apps.pricing.services.ingestion._safe_fetch", side_effect=fake_all_down):
            for i in range(4):
                r = sync_silver_spot()
                self.assertEqual(r.status, "failed")
                self.config.refresh_from_db()
                self.assertFalse(self.config.is_frozen)

            r5 = sync_silver_spot()
            self.assertEqual(r5.status, "failed")

        self.config.refresh_from_db()
        self.assertTrue(self.config.is_frozen)
        self.assertIn("Auto-freeze", self.config.freeze_reason)

        # Next tick skips external calls while frozen
        with patch("apps.pricing.services.ingestion._safe_fetch") as mock_fetch:
            r6 = sync_silver_spot()
            self.assertEqual(r6.status, "skipped_frozen")
            mock_fetch.assert_not_called()

    def test_manual_override_works_even_when_frozen(self):
        self.config.is_frozen = True
        self.config.primary_provider = SpotProviderChoices.MANUAL
        self.config.manual_spot_override_usd = Decimal("33.1000")
        self.config.save()

        res = sync_silver_spot()
        self.assertEqual(res.status, "updated")
        self.assertEqual(res.provider, "Manual Override")
        self.assertEqual(res.effective_price_usd_oz, Decimal("33.1000"))

    def test_weekend_unchanged_price_does_not_fail(self):
        def fake_same(provider_key, config):
            return _quote(provider_key, provider_key, "32.0000"), None

        with patch("apps.pricing.services.ingestion._safe_fetch", side_effect=fake_same):
            res = sync_silver_spot()

        self.assertEqual(res.status, "updated")
        self.assertEqual(SpotPrice.objects.get(metal="XAG").consecutive_failures, 0)
