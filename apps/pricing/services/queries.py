"""Read-only query and payload builders for public spot & live pricing endpoints."""
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.utils import timezone

from apps.pricing.models import PricingConfig, SpotPrice, SpotPriceHistory, SpotResolutionChoices
from apps.pricing.services.calculator import calculate_spot_unit_rates, round_usd

RANGE_CONFIG: dict[str, dict] = {
    "24H": {
        "delta": timedelta(hours=24),
        "preferred_resolutions": [SpotResolutionChoices.ONE_MINUTE, SpotResolutionChoices.ONE_HOUR],
        "max_points": 48,
        "fmt": "%I:%M %p",
    },
    "1W": {
        "delta": timedelta(days=7),
        "preferred_resolutions": [SpotResolutionChoices.ONE_HOUR, SpotResolutionChoices.ONE_MINUTE, SpotResolutionChoices.ONE_DAY],
        "max_points": 42,
        "fmt": "%a %I %p",
    },
    "1M": {
        "delta": timedelta(days=30),
        "preferred_resolutions": [SpotResolutionChoices.ONE_HOUR, SpotResolutionChoices.ONE_DAY, SpotResolutionChoices.ONE_MINUTE],
        "max_points": 30,
        "fmt": "%b %d",
    },
    "1Y": {
        "delta": timedelta(days=365),
        "preferred_resolutions": [SpotResolutionChoices.ONE_DAY, SpotResolutionChoices.ONE_HOUR],
        "max_points": 52,
        "fmt": "%b %y",
    },
    "5Y": {
        "delta": timedelta(days=365 * 5),
        "preferred_resolutions": [SpotResolutionChoices.ONE_DAY, SpotResolutionChoices.ONE_HOUR],
        "max_points": 60,
        "fmt": "%b %Y",
    },
}


def _to_json_usd(value: Decimal | None, fallback: Decimal = Decimal("0.00")) -> float:
    return float(round_usd(value if value is not None else fallback))


def _format_label(dt: datetime, fmt: str) -> str:
    # Remove leading zero on day/hour across Windows & Linux cleanly
    label = dt.astimezone(dt_timezone.utc).strftime(fmt)
    return label.lstrip("0").replace(" 0", " ")


def _downsample(rows: list, max_points: int) -> list:
    if len(rows) <= max_points:
        return rows
    step = (len(rows) - 1) / (max_points - 1)
    indices = sorted({round(i * step) for i in range(max_points)})
    return [rows[idx] for idx in indices]


def build_public_spot_payload(spot: SpotPrice, config: PricingConfig) -> dict:
    """Build storefront-safe XAG/USD quote (strictly omits raw/offset/markup fields)."""
    rates = calculate_spot_unit_rates(spot.price_usd_oz)
    effective_oz = rates["price_usd_oz"]
    updated_at_ms = int((spot.fetched_at or spot.updated_at).timestamp() * 1000)

    return {
        "metal": spot.metal,
        "price_usd_oz": float(effective_oz),
        "price_usd_gram": float(rates["price_usd_gram"]),
        "price_usd_kg": float(rates["price_usd_kg"]),
        "previous_close": _to_json_usd(spot.previous_close, effective_oz),
        "open_24h": _to_json_usd(spot.open_24h, effective_oz),
        "high_24h": _to_json_usd(spot.high_24h, effective_oz),
        "low_24h": _to_json_usd(spot.low_24h, effective_oz),
        "change_usd": _to_json_usd(spot.change_usd),
        "change_percent": _to_json_usd(spot.change_percent),
        "provider": spot.provider,
        "is_frozen": config.is_frozen,
        "updated_at": updated_at_ms,
    }


def get_spot_history_points(range_key: str) -> list[dict]:
    """Return ordered, downsampled spot history points for the requested chart range."""
    cfg = RANGE_CONFIG[range_key]
    cutoff = timezone.now() - cfg["delta"]

    rows: list[SpotPriceHistory] = []
    for res in cfg["preferred_resolutions"]:
        rows = list(
            SpotPriceHistory.objects.filter(
                metal="XAG",
                resolution=res,
                recorded_at__gte=cutoff,
            ).order_by("recorded_at")
        )
        if rows:
            break

    sampled = _downsample(rows, cfg["max_points"])
    return [
        {
            "timestamp": int(row.recorded_at.timestamp() * 1000),
            "label": _format_label(row.recorded_at, cfg["fmt"]),
            "price": _to_json_usd(row.price_usd_oz),
        }
        for row in sampled
    ]
