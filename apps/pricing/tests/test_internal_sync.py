"""Security and integration tests for POST /api/v1/internal/spot/sync/."""
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.pricing.services.ingestion import IngestionResult


@override_settings(INTERNAL_SYNC_SECRET="super-secret-cron-token")
class InternalSpotSyncApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_missing_or_wrong_secret_returns_403_envelope(self):
        r1 = self.client.post("/api/v1/internal/spot/sync/")
        self.assertEqual(r1.status_code, 403)
        self.assertEqual(r1.json()["error"]["code"], "FORBIDDEN")

        r2 = self.client.post(
            "/api/v1/internal/spot/sync/",
            HTTP_X_INTERNAL_SECRET="wrong-secret",
        )
        self.assertEqual(r2.status_code, 403)
        self.assertEqual(r2.json()["error"]["code"], "FORBIDDEN")

    def test_valid_secret_triggers_sync_and_returns_200(self):
        res = IngestionResult(
            status="updated",
            provider="GoldPrice.org",
            raw_price_usd_oz=Decimal("41.5800"),
            effective_price_usd_oz=Decimal("41.5800"),
            cross_checked=True,
            message="Updated.",
        )
        with patch("apps.pricing.views.sync_silver_spot", return_value=res) as mock_sync:
            resp = self.client.post(
                "/api/v1/internal/spot/sync/",
                HTTP_X_INTERNAL_SECRET="super-secret-cron-token",
            )
            mock_sync.assert_called_once()

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Cache-Control"], "no-store")
        data = resp.json()
        self.assertEqual(data["status"], "updated")
        self.assertEqual(data["effectivePriceUsdOz"], 41.58)
        self.assertTrue(data["crossChecked"])
