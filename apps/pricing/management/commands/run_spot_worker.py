"""Persistent Railway background worker: 60s silver spot sync + 5s email outbox hook."""
import logging
import signal
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.pricing.models import PricingConfig
from apps.pricing.services.ingestion import sync_silver_spot

logger = logging.getLogger(__name__)
EMAIL_POLL_INTERVAL_SECONDS = 5


def flush_email_outbox_hook() -> None:
    """Invoke Resend email outbox dispatcher once wired in TASK-013."""
    try:
        from apps.orders.services.notifications import flush_pending_order_emails
    except ImportError:
        return
    flush_pending_order_emails()


class Command(BaseCommand):
    help = "Runs the continuous BMcoins silver spot worker (60s) and email outbox hook (5s)."

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._stop_requested = False

    def add_arguments(self, parser):
        parser.add_argument(
            "--max-cycles",
            type=int,
            default=0,
            help="Stop after N spot sync cycles (0 = run forever).",
        )

    def _handle_shutdown(self, signum, frame):
        self.stdout.write(f"Received signal {signum}; shutting down gracefully...")
        self._stop_requested = True

    def handle(self, *args, **options):
        self._stop_requested = False
        signal.signal(signal.SIGTERM, self._handle_shutdown)
        signal.signal(signal.SIGINT, self._handle_shutdown)

        max_cycles = options.get("max_cycles") or 0
        cycles_done = 0
        last_spot_run: float | None = None
        last_email_run: float | None = None

        self.stdout.write(self.style.SUCCESS("BMcoins spot worker started."))

        while not self._stop_requested:
            now = time.monotonic()
            close_old_connections()

            try:
                interval = max(30, PricingConfig.get_solo().refresh_interval_seconds)
            except Exception as exc:
                logger.exception("Failed reading PricingConfig: %s", exc)
                interval = 60

            if last_spot_run is None or (now - last_spot_run) >= interval:
                try:
                    result = sync_silver_spot()
                    self.stdout.write(
                        f"[spot:{result.status}] provider={result.provider or '-'} "
                        f"price={result.effective_price_usd_oz or '-'} "
                        f"cross_checked={result.cross_checked}"
                    )
                except Exception as exc:
                    logger.exception("Unhandled error in spot sync tick: %s", exc)
                last_spot_run = time.monotonic()
                cycles_done += 1

                if max_cycles and cycles_done >= max_cycles:
                    break

            if last_email_run is None or (now - last_email_run) >= EMAIL_POLL_INTERVAL_SECONDS:
                try:
                    flush_email_outbox_hook()
                except Exception as exc:
                    logger.exception("Unhandled error in email outbox hook: %s", exc)
                last_email_run = time.monotonic()

            if self._stop_requested:
                break
            time.sleep(1.0)

        self.stdout.write(self.style.SUCCESS("BMcoins spot worker stopped cleanly."))
