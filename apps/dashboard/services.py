"""Dashboard KPI queries and live spot banner view-model builder."""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from apps.catalog.models import Product
from apps.orders.models import Order, OrderStatusChoices
from apps.orders.services.whatsapp import build_whatsapp_url
from apps.pricing.models import PricingConfig, SpotPrice
from apps.pricing.services.calculator import calculate_spot_unit_rates, round_usd

ACTIVE_PIPELINE_STATUSES = [
    OrderStatusChoices.NEW,
    OrderStatusChoices.CONTACTED,
    OrderStatusChoices.CONFIRMED,
    OrderStatusChoices.PAID,
    OrderStatusChoices.SHIPPED,
    OrderStatusChoices.DELIVERED,
]

STATUS_BADGE_MAP = {
    OrderStatusChoices.NEW: "badge-danger",
    OrderStatusChoices.CONTACTED: "badge-info",
    OrderStatusChoices.CONFIRMED: "badge-primary",
    OrderStatusChoices.PAID: "badge-success",
    OrderStatusChoices.SHIPPED: "badge-secondary",
    OrderStatusChoices.DELIVERED: "badge-dark",
    OrderStatusChoices.CANCELLED: "badge-light",
}

PRIMARY_PROVIDER_NAMES = {
    "goldprice_org": "goldprice.org",
    "gold_api": "gold-api.com",
    "yahoo_finance": "yahoo finance (si=f fallback)",
    "manual": "manual override",
}


def _safe_reverse(name: str, args=None) -> str:
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return "#"


def get_dashboard_overview_context() -> dict:
    """Assemble live spot banner, 4 KPI cards, and recent 10 orders safely on any DB state."""
    now = timezone.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    thirty_days_ago = now - timedelta(days=30)

    config = PricingConfig.get_solo()
    spot = SpotPrice.objects.filter(metal="XAG").first()

    if spot is None:
        spot_ctx = {
            "available": False,
            "price_oz": None,
            "price_g": None,
            "price_kg": None,
            "change_usd": Decimal("0.00"),
            "change_percent": Decimal("0.00"),
            "is_up": True,
            "provider": "Not initialized",
            "cross_checked": False,
            "fetched_at": None,
            "status_key": "unavailable",
            "status_label": "No Spot Data",
        }
    else:
        rates = calculate_spot_unit_rates(spot.price_usd_oz)
        provider_lower = spot.provider.lower()
        expected_primary = PRIMARY_PROVIDER_NAMES.get(config.primary_provider, "")
        is_fallback = (
            config.primary_provider != "manual"
            and (
                "fallback" in provider_lower
                or (expected_primary and provider_lower != expected_primary)
            )
        )
        if config.is_frozen:
            status_key = "frozen"
            status_label = "Price Frozen"
        elif is_fallback:
            status_key = "fallback"
            status_label = "Fallback Active"
        else:
            status_key = "live"
            status_label = "Live Connected"

        spot_ctx = {
            "available": True,
            "price_oz": rates["price_usd_oz"],
            "price_g": rates["price_usd_gram"],
            "price_kg": rates["price_usd_kg"],
            "change_usd": round_usd(spot.change_usd),
            "change_percent": round_usd(spot.change_percent),
            "is_up": spot.change_usd >= 0,
            "provider": spot.provider,
            "cross_checked": spot.cross_checked,
            "fetched_at": spot.fetched_at,
            "status_key": status_key,
            "status_label": status_label,
        }

    # KPI Cards
    new_orders_count = Order.objects.filter(status=OrderStatusChoices.NEW).count()
    today_agg = Order.objects.filter(created_at__gte=today_start).exclude(
        status=OrderStatusChoices.CANCELLED
    ).aggregate(cnt=Count("id"), total=Sum("total_snapshot"))
    pipeline_agg = Order.objects.filter(
        created_at__gte=thirty_days_ago,
        status__in=ACTIVE_PIPELINE_STATUSES,
    ).aggregate(total=Sum("total_snapshot"))

    active_products_count = Product.objects.public_active().count()
    low_stock_count = Product.objects.public_active().filter(stock__lt=10).count()

    orders_changelist_url = _safe_reverse("admin:orders_order_changelist")
    products_changelist_url = _safe_reverse("admin:catalog_product_changelist")

    # Recent 10 orders
    recent_qs = Order.objects.annotate(items_count=Count("items")).order_by("-created_at")[:10]
    recent_orders = []
    for order in recent_qs:
        change_url = _safe_reverse("admin:orders_order_change", args=[order.pk])
        wa_url = build_whatsapp_url(
            order.phone,
            f"Hi {order.first_name}, regarding your BMcoins order #{order.order_number}.",
        )
        recent_orders.append(
            {
                "order_number": order.order_number,
                "customer_name": order.customer_full_name,
                "items_count": order.items_count,
                "total_snapshot": round_usd(order.total_snapshot),
                "spot_snapshot": round_usd(order.spot_price_snapshot),
                "status_label": order.get_status_display(),
                "status_badge": STATUS_BADGE_MAP.get(order.status, "badge-secondary"),
                "created_at": order.created_at,
                "change_url": change_url,
                "whatsapp_url": wa_url,
            }
        )

    return {
        "spot": spot_ctx,
        "pricing_config": config,
        "kpis": {
            "new_orders_count": new_orders_count,
            "new_orders_url": f"{orders_changelist_url}?status__exact=new"
            if orders_changelist_url != "#"
            else "#",
            "today_orders_count": today_agg["cnt"] or 0,
            "today_orders_usd": round_usd(today_agg["total"] or Decimal("0.00")),
            "today_orders_url": orders_changelist_url,
            "monthly_pipeline_usd": round_usd(pipeline_agg["total"] or Decimal("0.00")),
            "orders_url": orders_changelist_url,
            "active_products_count": active_products_count,
            "low_stock_count": low_stock_count,
            "products_url": products_changelist_url,
        },
        "recent_orders": recent_orders,
    }
