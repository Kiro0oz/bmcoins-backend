"""Unit tests for pricing management commands (fetch_spot_once, run_spot_worker, prune, backfill)."""
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from apps.pricing.management.commands.run_spot_worker import Command as WorkerCommand
from apps.pricing.models import SpotPriceHistory, SpotResolutionChoices
from apps.pricing.services.history import prune_spot_history
from apps.pricing.services.ingestion import IngestionResult


class PricingCommandsTests(TestCase):
    def test_fetch_spot_once_success_and_fail_flag(self):
        ok_res = IngestionResult(
            status="updated",
            provider="GoldPrice.org",
            raw_price_usd_oz=Decimal("32.1400"),
            effective_price_usd_oz=Decimal("32.1400"),
            cross_checked=True,
            message="Updated.",
        )
        out = StringIO()
        with patch("apps.pricing.management.commands.fetch_spot_once.sync_silver_spot", return_value=ok_res):
            call_command("fetch_spot_once", stdout=out)
        self.assertIn("[updated]", out.getvalue())

        fail_res = IngestionResult(status="failed", message="All down")
        with patch("apps.pricing.management.commands.fetch_spot_once.sync_silver_spot", return_value=fail_res):
            with self.assertRaises(CommandError):
                call_command("fetch_spot_once", "--fail-on-error", stderr=StringIO())

    def test_prune_spot_history_downsamples_correctly(self):
        now = timezone.now()
        old_1m_a = now - timedelta(hours=50, minutes=10)
        old_1m_b = now - timedelta(hours=50, minutes=5)
        recent_1m = now - timedelta(hours=2)
        old_1h = now - timedelta(days=40)
        recent_1h = now - timedelta(days=5)

        SpotPriceHistory.objects.bulk_create(
            [
                SpotPriceHistory(metal="XAG", resolution="1m", price_usd_oz=Decimal("31.0000"), recorded_at=old_1m_a),
                SpotPriceHistory(metal="XAG", resolution="1m", price_usd_oz=Decimal("31.2500"), recorded_at=old_1m_b),
                SpotPriceHistory(metal="XAG", resolution="1m", price_usd_oz=Decimal("32.1000"), recorded_at=recent_1m),
                SpotPriceHistory(metal="XAG", resolution="1h", price_usd_oz=Decimal("29.5000"), recorded_at=old_1h),
                SpotPriceHistory(metal="XAG", resolution="1h", price_usd_oz=Decimal("31.8000"), recorded_at=recent_1h),
            ]
        )

        stats = prune_spot_history(now=now)
        self.assertEqual(stats, {"created_1h": 1, "deleted_1m": 2, "created_1d": 1, "deleted_1h": 1})

        # Recent 1m kept; old 1m rolled up to 1h (latest bucket price 31.25)
        self.assertEqual(SpotPriceHistory.objects.filter(resolution=SpotResolutionChoices.ONE_MINUTE).count(), 1)
        self.assertEqual(SpotPriceHistory.objects.filter(resolution=SpotResolutionChoices.ONE_HOUR).count(), 2)
        self.assertEqual(SpotPriceHistory.objects.filter(resolution=SpotResolutionChoices.ONE_DAY).count(), 1)
        self.assertEqual(
            SpotPriceHistory.objects.get(resolution=SpotResolutionChoices.ONE_DAY).price_usd_oz,
            Decimal("29.5000"),
        )

    def test_backfill_spot_history_is_idempotent(self):
        payload = {
            "chart": {
                "result": [
                    {
                        "timestamp": [1735689600, 1735776000],
                        "indicators": {"quote": [{"close": [29.45, 29.88]}]},
                    }
                ]
            }
        }
        mock_resp = MagicMock()
        mock_resp.json.return_value = payload
        mock_resp.raise_for_status.return_value = None

        with patch("apps.pricing.services.history.requests.get", return_value=mock_resp):
            out1 = StringIO()
            call_command("backfill_spot_history", stdout=out1)
            self.assertIn("inserted 2 daily points", out1.getvalue())

            out2 = StringIO()
            call_command("backfill_spot_history", stdout=out2)
            self.assertIn("inserted 0 daily points", out2.getvalue())

        self.assertEqual(SpotPriceHistory.objects.filter(resolution="1d").count(), 2)

    def test_run_spot_worker_stops_cleanly_on_max_cycles_and_signal(self):
        res = IngestionResult(status="updated", provider="GoldPrice.org", effective_price_usd_oz=Decimal("32.1400"))
        out = StringIO()
        with patch("apps.pricing.management.commands.run_spot_worker.sync_silver_spot", return_value=res) as mock_sync:
            with patch("apps.pricing.management.commands.run_spot_worker.time.sleep"):
                call_command("run_spot_worker", "--max-cycles=1", stdout=out)
            mock_sync.assert_called_once()
        self.assertIn("stopped cleanly", out.getvalue())

        cmd = WorkerCommand()
        cmd.stdout = StringIO()
        cmd._handle_shutdown(15, None)
        self.assertTrue(cmd._stop_requested)
