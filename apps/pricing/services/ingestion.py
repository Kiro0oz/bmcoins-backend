"""Dual-verified silver spot ingestion pipeline with sanity guards and auto-freeze."""
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Max, Min
from django.utils import timezone

from apps.pricing.models import (
    PricingConfig,
    SpotPrice,
    SpotPriceHistory,
    SpotProviderChoices,
    SpotResolutionChoices,
)
from apps.pricing.providers import SpotProviderError, SpotQuote, get_provider

logger = logging.getLogger(__name__)
SPOT_QUANT = Decimal("0.0001")
HUNDRED = Decimal("100")


@dataclass(frozen=True)
class IngestionResult:
    status: str  # "updated" | "skipped_frozen" | "failed"
    provider: str | None = None
    raw_price_usd_oz: Decimal | None = None
    effective_price_usd_oz: Decimal | None = None
    cross_checked: bool = False
    message: str = ""


def _pct_diff(a: Decimal, b: Decimal) -> Decimal:
    base = abs(b)
    if base == 0:
        return HUNDRED
    return (abs(a - b) / base) * HUNDRED


def _validate_quote_sanity(
    quote: SpotQuote,
    config: PricingConfig,
    last_raw: Decimal | None,
    dual_confirmed: bool = False,
) -> tuple[bool, str]:
    """Validate absolute bounds and single-tick spike guardrails."""
    price = quote.price_usd_oz
    if price < config.min_valid_spot_usd or price > config.max_valid_spot_usd:
        return (
            False,
            (
                f"{quote.provider_name} price ${price} outside valid bounds "
                f"(${config.min_valid_spot_usd}–${config.max_valid_spot_usd})."
            ),
        )

    if last_raw is not None and last_raw > 0 and not dual_confirmed:
        tick_change = _pct_diff(price, last_raw)
        if tick_change > config.max_single_tick_change_percent:
            return (
                False,
                (
                    f"{quote.provider_name} unconfirmed tick jump of {tick_change:.2f}% "
                    f"(${last_raw} -> ${price}) exceeds max "
                    f"{config.max_single_tick_change_percent}%."
                ),
            )

    return True, ""


def _safe_fetch(provider_key: str, config: PricingConfig) -> tuple[SpotQuote | None, str | None]:
    try:
        provider = get_provider(provider_key, pricing_config=config)
        return provider.fetch_silver_spot(), None
    except SpotProviderError as exc:
        logger.warning("Spot provider '%s' failed: %s", provider_key, exc)
        return None, str(exc)


def _record_failure(config: PricingConfig, last_spot: SpotPrice | None, error_msg: str) -> IngestionResult:
    """Increment failure counter and trigger auto-freeze at threshold."""
    now = timezone.now()
    if last_spot is None:
        return IngestionResult(status="failed", message=error_msg)

    with transaction.atomic():
        spot = SpotPrice.objects.select_for_update().get(pk=last_spot.pk)
        spot.consecutive_failures += 1
        spot.last_error = error_msg[:2000]
        spot.fetched_at = now
        spot.save(update_fields=["consecutive_failures", "last_error", "fetched_at", "updated_at"])

        if spot.consecutive_failures >= config.max_consecutive_failures and not config.is_frozen:
            config.is_frozen = True
            config.freeze_reason = (
                f"Auto-freeze after {spot.consecutive_failures} failed spot ticks: {error_msg[:180]}"
            )
            config.save()
            logger.error("AUTO-FREEZE triggered for silver spot: %s", config.freeze_reason)

    return IngestionResult(status="failed", message=error_msg)


def _persist_spot(
    quote: SpotQuote,
    config: PricingConfig,
    last_spot: SpotPrice | None,
    cross_checked: bool,
) -> IngestionResult:
    raw_price = quote.price_usd_oz.quantize(SPOT_QUANT, rounding=ROUND_HALF_UP)
    offset = (config.spot_offset_usd or Decimal("0.0000")).quantize(
        SPOT_QUANT, rounding=ROUND_HALF_UP
    )
    effective_price = (raw_price + offset).quantize(SPOT_QUANT, rounding=ROUND_HALF_UP)
    now = quote.fetched_at or timezone.now()

    # Keep daily change grounded against raw quote previous_close so offset doesn't fake gains
    if quote.previous_close is not None and quote.previous_close > 0:
        previous_close = (quote.previous_close + offset).quantize(
            SPOT_QUANT, rounding=ROUND_HALF_UP
        )
        change_usd = (raw_price - quote.previous_close).quantize(
            SPOT_QUANT, rounding=ROUND_HALF_UP
        )
        change_pct = ((change_usd / quote.previous_close) * HUNDRED).quantize(
            SPOT_QUANT, rounding=ROUND_HALF_UP
        )
    elif last_spot is not None and last_spot.previous_close and last_spot.previous_close > 0:
        previous_close = last_spot.previous_close
        change_usd = (effective_price - previous_close).quantize(
            SPOT_QUANT, rounding=ROUND_HALF_UP
        )
        change_pct = ((change_usd / previous_close) * HUNDRED).quantize(
            SPOT_QUANT, rounding=ROUND_HALF_UP
        )
    else:
        previous_close = effective_price
        change_usd = Decimal("0.0000")
        change_pct = Decimal("0.0000")

    with transaction.atomic():
        SpotPriceHistory.objects.create(
            metal="XAG",
            resolution=SpotResolutionChoices.ONE_MINUTE,
            price_usd_oz=effective_price,
            provider=quote.provider_name,
            recorded_at=now,
        )

        cutoff_24h = now - timedelta(hours=24)
        agg = SpotPriceHistory.objects.filter(
            metal="XAG", recorded_at__gte=cutoff_24h
        ).aggregate(hi=Max("price_usd_oz"), lo=Min("price_usd_oz"))
        high_24h = max(agg["hi"] or effective_price, effective_price)
        low_24h = min(agg["lo"] or effective_price, effective_price)

        open_24h = (
            last_spot.open_24h
            if (last_spot and last_spot.open_24h)
            else previous_close
        )

        SpotPrice.objects.update_or_create(
            metal="XAG",
            defaults={
                "raw_price_usd_oz": raw_price,
                "price_usd_oz": effective_price,
                "previous_close": previous_close,
                "open_24h": open_24h,
                "high_24h": high_24h,
                "low_24h": low_24h,
                "change_usd": change_usd,
                "change_percent": change_pct,
                "provider": quote.provider_name,
                "cross_checked": cross_checked,
                "consecutive_failures": 0,
                "last_error": "",
                "fetched_at": now,
            },
        )

    return IngestionResult(
        status="updated",
        provider=quote.provider_name,
        raw_price_usd_oz=raw_price,
        effective_price_usd_oz=effective_price,
        cross_checked=cross_checked,
        message=f"Updated XAG/USD to ${effective_price:.2f} via {quote.provider_name}.",
    )


def sync_silver_spot() -> IngestionResult:
    """Execute one dual-verified silver spot ingestion cycle with failover & sanity checks."""
    config = PricingConfig.get_solo()
    last_spot = SpotPrice.objects.filter(metal="XAG").first()
    last_raw = last_spot.raw_price_usd_oz if last_spot else None

    # 1. Manual override bypasses external feeds (and works even if frozen)
    if config.primary_provider == SpotProviderChoices.MANUAL:
        quote, err = _safe_fetch(SpotProviderChoices.MANUAL, config)
        if quote is None:
            return _record_failure(config, last_spot, err or "Manual override failed.")
        valid, reason = _validate_quote_sanity(quote, config, last_raw, dual_confirmed=True)
        if not valid:
            return _record_failure(config, last_spot, reason)
        return _persist_spot(quote, config, last_spot, cross_checked=False)

    # 2. Respect active freeze
    if config.is_frozen:
        return IngestionResult(
            status="skipped_frozen",
            message=config.freeze_reason or "Spot feed is frozen.",
        )

    # 3. Fetch Primary & (optionally) Secondary concurrently
    primary_key = config.primary_provider
    fallback_key = config.fallback_provider
    use_secondary = (
        config.enable_cross_check
        and fallback_key
        and fallback_key != primary_key
    )

    errors: list[str] = []
    primary_quote: SpotQuote | None = None
    secondary_quote: SpotQuote | None = None

    if use_secondary:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_primary = pool.submit(_safe_fetch, primary_key, config)
            f_secondary = pool.submit(_safe_fetch, fallback_key, config)
            primary_quote, err1 = f_primary.result()
            secondary_quote, err2 = f_secondary.result()
        if err1:
            errors.append(err1)
        if err2:
            errors.append(err2)
    else:
        primary_quote, err1 = _safe_fetch(primary_key, config)
        if err1:
            errors.append(err1)
        if primary_quote is None and fallback_key and fallback_key != primary_key:
            secondary_quote, err2 = _safe_fetch(fallback_key, config)
            if err2:
                errors.append(err2)

    # 4. Select candidate & run cross-check + sanity validation
    candidates: list[tuple[SpotQuote, bool, bool]] = []  # (quote, cross_checked, dual_confirmed)

    if primary_quote and secondary_quote:
        diff_pct = _pct_diff(primary_quote.price_usd_oz, secondary_quote.price_usd_oz)
        if diff_pct <= config.cross_check_tolerance_percent:
            candidates.append((primary_quote, True, True))
            candidates.append((secondary_quote, False, False))
        else:
            logger.warning(
                "Spot cross-check divergence %.2f%% (%s=$%s vs %s=$%s).",
                diff_pct,
                primary_quote.provider_name,
                primary_quote.price_usd_oz,
                secondary_quote.provider_name,
                secondary_quote.price_usd_oz,
            )
            if last_raw is not None:
                p_dist = abs(primary_quote.price_usd_oz - last_raw)
                s_dist = abs(secondary_quote.price_usd_oz - last_raw)
                ordered = (
                    [primary_quote, secondary_quote]
                    if p_dist <= s_dist
                    else [secondary_quote, primary_quote]
                )
            else:
                ordered = [primary_quote, secondary_quote]
            for q in ordered:
                candidates.append((q, False, False))
    elif primary_quote:
        candidates.append((primary_quote, False, False))
    elif secondary_quote:
        candidates.append((secondary_quote, False, False))

    for quote, cross_checked, dual_confirmed in candidates:
        valid, reason = _validate_quote_sanity(
            quote, config, last_raw, dual_confirmed=dual_confirmed
        )
        if valid:
            return _persist_spot(quote, config, last_spot, cross_checked=cross_checked)
        errors.append(reason)
        logger.warning("Rejected spot quote: %s", reason)

    # 5. Emergency Fallback #2 (e.g., Yahoo Finance SI=F)
    tertiary_key = config.tertiary_provider
    if tertiary_key and tertiary_key not in {primary_key, fallback_key}:
        tertiary_quote, err3 = _safe_fetch(tertiary_key, config)
        if err3:
            errors.append(err3)
        elif tertiary_quote is not None:
            valid, reason = _validate_quote_sanity(
                tertiary_quote, config, last_raw, dual_confirmed=False
            )
            if valid:
                return _persist_spot(
                    tertiary_quote, config, last_spot, cross_checked=False
                )
            errors.append(reason)

    combined_error = " | ".join(errors) if errors else "No valid silver spot quote received."
    return _record_failure(config, last_spot, combined_error)
