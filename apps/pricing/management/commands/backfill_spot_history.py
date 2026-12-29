"""One-time idempotent command backfilling 5Y daily silver chart history."""
from django.core.management.base import BaseCommand, CommandError

from apps.pricing.providers.base import SpotProviderError
from apps.pricing.services.history import backfill_spot_history


class Command(BaseCommand):
    help = "Idempotently backfills daily historical XAG/USD points for 1M/1Y/5Y charts."

    def add_arguments(self, parser):
        parser.add_argument(
            "--range",
            dest="chart_range",
            default="5y",
            help="Yahoo Finance chart range (default: 5y).",
        )

    def handle(self, *args, **options):
        try:
            inserted = backfill_spot_history(chart_range=options["chart_range"])
        except SpotProviderError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Backfill complete: inserted {inserted} daily points."))
