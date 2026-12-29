"""Management command executing a single dual-verified silver spot sync."""
from django.core.management.base import BaseCommand, CommandError

from apps.pricing.services.ingestion import sync_silver_spot


class Command(BaseCommand):
    help = "Fetches and stores the live XAG/USD silver spot price once."

    def add_arguments(self, parser):
        parser.add_argument(
            "--fail-on-error",
            action="store_true",
            help="Exit with non-zero status code if spot sync fails.",
        )

    def handle(self, *args, **options):
        result = sync_silver_spot()
        summary = (
            f"[{result.status}] provider={result.provider or '-'} "
            f"price={result.effective_price_usd_oz or '-'} "
            f"cross_checked={result.cross_checked} msg={result.message}"
        )
        if result.status == "failed":
            self.stderr.write(self.style.ERROR(summary))
            if options.get("fail_on_error"):
                raise CommandError(result.message)
            return
        self.stdout.write(self.style.SUCCESS(summary))
