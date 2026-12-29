"""Tests for Jazzmin PricingConfig, SpotPrice, SpotPriceHistory, and Core Admins."""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import CustomerReview, StoreSettings
from apps.pricing.models import PricingConfig, SpotPrice, SpotPriceHistory
from apps.pricing.services.ingestion import IngestionResult

User = get_user_model()


class PricingAndCoreAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="pricing_admin",
            email="admin@bmcoins.com",
            password="StrongPassword!123",
        )
        self.client.force_login(self.admin)
        self.spot = SpotPrice.objects.create(
            metal="XAG",
            price_usd_oz=Decimal("32.5000"),
            raw_price_usd_oz=Decimal("32.5000"),
            provider="GoldPrice.org",
            fetched_at=timezone.now(),
        )
        SpotPriceHistory.objects.create(
            metal="XAG",
            resolution="1m",
            price_usd_oz=Decimal("32.5000"),
            provider="GoldPrice.org",
            recorded_at=timezone.now(),
        )
        CustomerReview.objects.create(
            author="Sam",
            title="Great bar",
            comment="Fast shipping!",
            rating=5,
        )

    def test_pricing_config_singleton_redirects_to_pk_1_and_disables_add_delete(self):
        res = self.client.get(reverse("admin:pricing_pricingconfig_changelist"))
        self.assertEqual(res.status_code, 302)
        self.assertIn("/pricing/pricingconfig/1/change/", res["Location"])

        # Add and delete forbidden
        self.assertEqual(self.client.get(reverse("admin:pricing_pricingconfig_add")).status_code, 403)
        self.assertEqual(
            self.client.get(reverse("admin:pricing_pricingconfig_delete", args=[1])).status_code,
            403,
        )

    @patch("apps.pricing.admin.sync_silver_spot")
    def test_spot_price_fetch_now_action(self, mock_sync):
        mock_sync.return_value = IngestionResult(
            status="updated",
            provider="GoldPrice.org",
            raw_price_usd_oz=Decimal("33.0000"),
            effective_price_usd_oz=Decimal("33.0000"),
            cross_checked=True,
            message="ok",
        )
        res = self.client.post(
            reverse("admin:pricing_spotprice_changelist"),
            {"action": "fetch_spot_now", "_selected_action": [str(self.spot.pk)]},
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        mock_sync.assert_called_once()
        self.assertContains(res, "$33.00/oz")

    def test_spot_history_is_read_only(self):
        self.assertEqual(self.client.get(reverse("admin:pricing_spotpricehistory_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:pricing_spotpricehistory_add")).status_code, 403)

    def test_store_settings_singleton_and_customer_review_admin(self):
        res = self.client.get(reverse("admin:core_storesettings_changelist"))
        self.assertEqual(res.status_code, 302)
        self.assertIn("/core/storesettings/1/change/", res["Location"])
        self.assertEqual(self.client.get(reverse("admin:core_storesettings_add")).status_code, 403)
        self.assertEqual(
            self.client.get(reverse("admin:core_storesettings_delete", args=[1])).status_code,
            403,
        )

        res_rev = self.client.get(reverse("admin:core_customerreview_changelist"))
        self.assertEqual(res_rev.status_code, 200)
        self.assertContains(res_rev, "Great bar")
