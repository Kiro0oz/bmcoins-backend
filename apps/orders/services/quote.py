"""Server-side cart quoting, availability enforcement, and 10-minute PriceLock service."""
import uuid
from collections import OrderedDict
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework import status

from apps.catalog.models import Product, ProductStatusChoices
from apps.core.exceptions import BMcoinsAPIException
from apps.orders.models import PriceLock
from apps.pricing.models import PricingConfig, SpotPrice
from apps.pricing.services.calculator import (
    calculate_internal_price,
    format_tier_label,
    round_usd,
)

MAX_ITEM_QTY = 10_000


def normalize_cart_items(raw_items: list[dict]) -> list[tuple[uuid.UUID, int]]:
    """Validate and merge duplicate product_id entries while preserving order."""
    if not raw_items:
        raise BMcoinsAPIException(
            detail="Cart cannot be empty.",
            code="EMPTY_CART",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    merged: OrderedDict[uuid.UUID, int] = OrderedDict()
    for entry in raw_items:
        raw_id = str(entry.get("product_id") or "").strip()
        try:
            pid = uuid.UUID(raw_id)
        except ValueError as exc:
            raise BMcoinsAPIException(
                detail=f"Invalid product ID: {raw_id!r}",
                code="INVALID_PRODUCT_ID",
                status_code=status.HTTP_400_BAD_REQUEST,
            ) from exc

        qty = entry.get("quantity")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            raise BMcoinsAPIException(
                detail="Quantity must be an integer >= 1.",
                code="INVALID_QUANTITY",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={"productId": str(pid)},
            )
        new_qty = merged.get(pid, 0) + qty
        if new_qty > MAX_ITEM_QTY:
            raise BMcoinsAPIException(
                detail=f"Maximum quantity per item is {MAX_ITEM_QTY:,}.",
                code="INVALID_QUANTITY",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={"productId": str(pid), "maxQty": MAX_ITEM_QTY},
            )
        merged[pid] = new_qty

    return list(merged.items())


def get_orderable_pricing_context() -> tuple[SpotPrice, PricingConfig]:
    """Return active spot & config, enforcing freeze and initialization checks."""
    config = PricingConfig.get_solo()
    if config.is_frozen and not config.allow_orders_during_freeze:
        raise BMcoinsAPIException(
            detail="Orders are temporarily paused while live silver pricing is frozen.",
            code="PRICING_FROZEN",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    spot = SpotPrice.objects.filter(metal="XAG").first()
    if spot is None:
        raise BMcoinsAPIException(
            detail="Live silver spot price is unavailable.",
            code="SPOT_UNAVAILABLE",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return spot, config


def price_cart_items(
    normalized_items: list[tuple[uuid.UUID, int]],
    spot_usd_oz: Decimal,
    global_markup_percent: Decimal,
) -> tuple[list[dict], list[dict], Decimal]:
    """Validate availability & compute authoritative public + internal cart snapshots."""
    product_ids = [pid for pid, _ in normalized_items]
    products = {
        p.id: p
        for p in Product.objects.public_active()
        .filter(id__in=product_ids)
        .select_related("category", "category__parent")
        .prefetch_related("tiers")
    }

    public_items: list[dict] = []
    internal_items: list[dict] = []
    subtotal = Decimal("0.00")

    for pid, qty in normalized_items:
        product = products.get(pid)
        if product is None:
            raise BMcoinsAPIException(
                detail="One or more products are unavailable or inactive.",
                code="PRODUCT_UNAVAILABLE",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={"productId": str(pid)},
            )

        if not product.is_orderable:
            raise BMcoinsAPIException(
                detail=f"{product.short_name} is currently {product.get_status_display()} and cannot be ordered.",
                code="PRODUCT_NOT_ORDERABLE",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={
                    "productId": str(product.id),
                    "productName": product.short_name,
                    "status": product.status,
                },
            )

        if (
            product.status == ProductStatusChoices.IN_STOCK
            and product.stock > 0
            and qty > product.stock
        ):
            raise BMcoinsAPIException(
                detail=f"Only {product.stock} units of {product.short_name} are currently available.",
                code="INSUFFICIENT_STOCK",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={
                    "productId": str(product.id),
                    "productName": product.short_name,
                    "availableStock": product.stock,
                    "requestedQuantity": qty,
                },
            )

        breakdown = calculate_internal_price(
            product=product,
            spot_usd_oz=spot_usd_oz,
            quantity=qty,
            global_markup_percent=global_markup_percent,
        )
        line_total = round_usd(breakdown.unit_price * qty)
        subtotal = round_usd(subtotal + line_total)
        tier_label = format_tier_label(breakdown.active_tier)

        public_items.append(
            {
                "product_id": str(product.id),
                "short_name": product.short_name,
                "quantity": qty,
                "unit_price": float(breakdown.unit_price),
                "tier_label": tier_label,
                "line_total": float(line_total),
            }
        )

        # Stored internally on PriceLock.items_snapshot for tamper-proof order creation
        internal_items.append(
            {
                "product_id": str(product.id),
                "product_name": product.name,
                "short_name": product.short_name,
                "sku": product.sku or "",
                "weight": str(product.weight),
                "weight_unit": product.weight_unit,
                "purity": str(product.purity),
                "status": product.status,
                "quantity": qty,
                "melt_value": str(breakdown.melt_value),
                "commission_applied": str(breakdown.commission_applied),
                "unit_price": str(breakdown.unit_price),
                "tier_label": tier_label,
                "line_total": str(line_total),
            }
        )

    return public_items, internal_items, subtotal


def create_cart_quote(raw_items: list[dict]) -> dict:
    """Validate cart, calculate authoritative totals, and persist a time-bounded PriceLock."""
    spot, config = get_orderable_pricing_context()
    normalized = normalize_cart_items(raw_items)
    public_items, internal_items, subtotal = price_cart_items(
        normalized_items=normalized,
        spot_usd_oz=spot.price_usd_oz,
        global_markup_percent=config.global_markup_percent,
    )

    duration_minutes = config.price_lock_minutes
    expires_at = timezone.now() + timedelta(minutes=duration_minutes)

    lock = PriceLock.objects.create(
        spot_price_usd_oz=spot.price_usd_oz,
        global_markup_percent=config.global_markup_percent,
        items_snapshot=internal_items,
        subtotal_usd=subtotal,
        expires_at=expires_at,
        is_used=False,
    )

    return {
        "lock_token": str(lock.token),
        "expires_at": expires_at,
        "lock_duration_seconds": duration_minutes * 60,
        "spot_price_usd_oz": float(round_usd(spot.price_usd_oz)),
        "items": public_items,
        "subtotal_usd": float(subtotal),
    }


def cleanup_expired_price_locks(days: int = 7) -> int:
    """Delete unused expired PriceLock records older than `days` days."""
    cutoff = timezone.now() - timedelta(days=days)
    deleted_count, _ = PriceLock.objects.filter(
        is_used=False,
        expires_at__lt=cutoff,
    ).delete()
    return deleted_count
