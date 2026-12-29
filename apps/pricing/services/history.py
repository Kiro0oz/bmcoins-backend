"""Spot price history retention (downsampling) and initial 5Y backfill services."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal, ROUND_HALF_UP

import requests
from django.db import transaction
from django.utils import timezone

from apps.pricing.models import SpotPriceHistory, SpotResolutionChoices
from apps.pricing.providers.base import DEFAULT_HEADERS, DEFAULT_TIMEOUT, SpotProviderError, to_decimal

SPOT_QUANT = Decimal("0.0001")
BACKFILL_ENDPOINT = "https://query1.finance.yahoo.com/v8/finance/chart/SI=F"


def prune_spot_history(now=None) -> dict[str, int]:
    """Downsample expired 1m ticks -> 1h rollups (>48h) and 1h -> 1d rollups (>35d)."""
    ref = now or timezone.now()
    cutoff_1m = ref - timedelta(hours=48)
    cutoff_1h = ref - timedelta(days=35)

    created_1h = 0
    deleted_1m = 0
    created_1d = 0
    deleted_1h = 0

    with transaction.atomic():
        # 1. Roll up 1m -> 1h
        old_1m = list(
            SpotPriceHistory.objects.filter(
                resolution=SpotResolutionChoices.ONE_MINUTE,
                recorded_at__lt=cutoff_1m,
            ).order_by("recorded_at")
        )
        if old_1m:
            buckets_1h: dict[tuple[str, datetime], list[SpotPriceHistory]] = defaultdict(list)
            for row in old_1m:
                dt_utc = row.recorded_at.astimezone(dt_timezone.utc)
                bucket_ts = dt_utc.replace(minute=0, second=0, microsecond=0)
                buckets_1h[(row.metal, bucket_ts)].append(row)

            for (metal, bucket_ts), rows in buckets_1h.items():
                # Use bucket close (latest row in bucket) or average if preferred; spec supports close
                latest = rows[-1]
                _, created = SpotPriceHistory.objects.get_or_create(
                    metal=metal,
                    resolution=SpotResolutionChoices.ONE_HOUR,
                    recorded_at=bucket_ts,
                    defaults={
                        "price_usd_oz": latest.price_usd_oz.quantize(
                            SPOT_QUANT, rounding=ROUND_HALF_UP
                        ),
                        "provider": latest.provider,
                    },
                )
                if created:
                    created_1h += 1

            deleted_1m, _ = SpotPriceHistory.objects.filter(
                pk__in=[r.pk for r in old_1m]
            ).delete()

        # 2. Roll up 1h -> 1d
        old_1h = list(
            SpotPriceHistory.objects.filter(
                resolution=SpotResolutionChoices.ONE_HOUR,
                recorded_at__lt=cutoff_1h,
            ).order_by("recorded_at")
        )
        if old_1h:
            buckets_1d: dict[tuple[str, datetime], list[SpotPriceHistory]] = defaultdict(list)
            for row in old_1h:
                dt_utc = row.recorded_at.astimezone(dt_timezone.utc)
                bucket_ts = dt_utc.replace(hour=0, minute=0, second=0, microsecond=0)
                buckets_1d[(row.metal, bucket_ts)].append(row)

            for (metal, bucket_ts), rows in buckets_1d.items():
                latest = rows[-1]
                _, created = SpotPriceHistory.objects.get_or_create(
                    metal=metal,
                    resolution=SpotResolutionChoices.ONE_DAY,
                    recorded_at=bucket_ts,
                    defaults={
                        "price_usd_oz": latest.price_usd_oz.quantize(
                            SPOT_QUANT, rounding=ROUND_HALF_UP
                        ),
                        "provider": latest.provider,
                    },
                )
                if created:
                    created_1d += 1

            deleted_1h, _ = SpotPriceHistory.objects.filter(
                pk__in=[r.pk for r in old_1h]
            ).delete()

    return {
        "created_1h": created_1h,
        "deleted_1m": deleted_1m,
        "created_1d": created_1d,
        "deleted_1h": deleted_1h,
    }


def backfill_spot_history(chart_range: str = "5y") -> int:
    """Idempotently seed daily historical XAG/USD chart points from Yahoo Finance SI=F."""
    try:
        response = requests.get(
            BACKFILL_ENDPOINT,
            params={"range": chart_range, "interval": "1d"},
            headers=DEFAULT_HEADERS,
            timeout=DEFAULT_TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
        result = payload["chart"]["result"][0]
        timestamps = result["timestamp"]
        closes = result["indicators"]["quote"][0]["close"]
    except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as exc:
        raise SpotProviderError(f"Backfill fetch failed: {exc}") from exc

    existing_dates = set(
        SpotPriceHistory.objects.filter(
            metal="XAG",
            resolution=SpotResolutionChoices.ONE_DAY,
        ).values_list("recorded_at", flat=True)
    )

    to_create = []
    for ts, close_val in zip(timestamps, closes):
        if close_val is None:
            continue
        day_dt = datetime.fromtimestamp(ts, tz=dt_timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        if day_dt in existing_dates:
            continue
        existing_dates.add(day_dt)
        price = to_decimal(close_val, "close")
        if price <= 0:
            continue
        to_create.append(
            SpotPriceHistory(
                metal="XAG",
                resolution=SpotResolutionChoices.ONE_DAY,
                price_usd_oz=price,
                provider="Yahoo Finance Backfill",
                recorded_at=day_dt,
            )
        )

    if to_create:
        SpotPriceHistory.objects.bulk_create(to_create, batch_size=500)
    return len(to_create)
