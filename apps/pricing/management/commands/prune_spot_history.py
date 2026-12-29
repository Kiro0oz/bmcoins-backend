"""Daily management command downsampling spot price history."""
from django.core.management.base import BaseCommand

from apps.pricing.services.history import prune_spot_history


class Command(BaseCommand):
    help = "Downsamples >48h 1m spot rows into 1h and >35d 1h rows into 1d rollups."

    def handle(self, *args, **options):
        stats = prune_spot_history()
        deleted_locks = 0
        try:
            from apps.orders.services.quote import cleanup_expired_price_locks

            deleted_locks = cleanup_expired_price_locks(days=7)
        except ImportError:
            pass
        self.stdout.write(
            self.style.SUCCESS(
                f"Prune complete: created_1h={stats['created_1h']} deleted_1m={stats['deleted_1m']} "
                f"created_1d={stats['created_1d']} deleted_1h={stats['deleted_1h']} "
                f"deleted_locks={deleted_locks}"
            )
        )
