"""Pricing API views: public spot, live Total prices, history, and secret-protected sync."""
import hmac

from django.conf import settings
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.catalog.models import Product
from apps.core.exceptions import BMcoinsAPIException
from apps.pricing.models import PricingConfig, SpotPrice
from apps.pricing.serializers import (
    InternalSyncResponseSerializer,
    LivePricesResponseSerializer,
    PublicSpotPriceSerializer,
    SpotHistoryResponseSerializer,
)
from apps.pricing.services.calculator import (
    calculate_public_price,
    calculate_public_tier_prices,
)
from apps.pricing.services.ingestion import sync_silver_spot
from apps.pricing.services.queries import (
    RANGE_CONFIG,
    build_public_spot_payload,
    get_spot_history_points,
)


def _get_live_spot_or_503() -> SpotPrice:
    spot = SpotPrice.objects.filter(metal="XAG").first()
    if spot is None:
        raise BMcoinsAPIException(
            detail="Live silver spot price is not initialized yet.",
            code="SPOT_UNAVAILABLE",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return spot


class SpotCurrentView(APIView):
    """Returns the latest public XAG/USD silver spot quote (edge-cached 15s)."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "spot_live"

    @extend_schema(
        summary="Current live silver spot price (XAG/USD)",
        responses={200: PublicSpotPriceSerializer},
        tags=["Pricing"],
    )
    def get(self, request):
        spot = _get_live_spot_or_503()
        config = PricingConfig.get_solo()
        payload = build_public_spot_payload(spot, config)
        resp = Response(payload, status=status.HTTP_200_OK)
        resp["Cache-Control"] = "public, max-age=15, s-maxage=15, stale-while-revalidate=15"
        return resp


class LivePricesView(APIView):
    """Broadcasts live spot + server-computed final Total prices for all active products."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "spot_live"

    @extend_schema(
        summary="Live spot price and server-computed Total prices (no commissions exposed)",
        responses={200: LivePricesResponseSerializer},
        tags=["Pricing"],
    )
    def get(self, request):
        spot = _get_live_spot_or_503()
        config = PricingConfig.get_solo()
        products_qs = Product.objects.public_active().prefetch_related("tiers")

        products_map: dict[str, dict] = {}
        for product in products_qs:
            pub = calculate_public_price(
                product=product,
                spot_usd_oz=spot.price_usd_oz,
                quantity=1,
                global_markup_percent=config.global_markup_percent,
            )
            tiers = calculate_public_tier_prices(
                product=product,
                spot_usd_oz=spot.price_usd_oz,
                global_markup_percent=config.global_markup_percent,
            )
            products_map[str(product.id)] = {
                "unit_price": float(pub.unit_price),
                "status": product.status,
                "is_orderable": product.is_orderable,
                "tiers": [
                    {
                        "min_qty": t["min_qty"],
                        "max_qty": t["max_qty"],
                        "unit_price": float(t["unit_price"]),
                    }
                    for t in tiers
                ],
            }

        payload = {
            "spot": build_public_spot_payload(spot, config),
            "products": products_map,
        }
        resp = Response(payload, status=status.HTTP_200_OK)
        resp["Cache-Control"] = "public, max-age=15, s-maxage=15, stale-while-revalidate=15"
        return resp


class SpotHistoryView(APIView):
    """Returns ordered historical spot points for 24H / 1W / 1M / 1Y / 5Y charts."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    @extend_schema(
        summary="Silver spot price history for charts",
        parameters=[
            OpenApiParameter(
                name="range",
                type=str,
                required=False,
                enum=list(RANGE_CONFIG.keys()),
                default="24H",
            )
        ],
        responses={200: SpotHistoryResponseSerializer, 400: dict},
        tags=["Pricing"],
    )
    def get(self, request):
        range_key = (request.query_params.get("range") or "24H").upper()
        if range_key not in RANGE_CONFIG:
            raise BMcoinsAPIException(
                detail=f"Invalid range '{range_key}'. Allowed values: {', '.join(RANGE_CONFIG.keys())}.",
                code="INVALID_RANGE",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        points = get_spot_history_points(range_key)
        payload = {"range": range_key, "metal": "XAG", "points": points}
        resp = Response(payload, status=status.HTTP_200_OK)
        resp["Cache-Control"] = "public, max-age=60, s-maxage=60"
        return resp


class InternalSpotSyncView(APIView):
    """Protected webhook triggering a single spot sync using X-Internal-Secret."""

    permission_classes = [AllowAny]
    throttle_classes = []

    @extend_schema(
        summary="Trigger internal silver spot sync (secret-protected)",
        request=None,
        responses={200: InternalSyncResponseSerializer, 403: dict},
        tags=["Internal"],
    )
    def post(self, request):
        expected = getattr(settings, "INTERNAL_SYNC_SECRET", "") or ""
        provided = request.headers.get("X-Internal-Secret", "") or ""
        if not expected or not hmac.compare_digest(
            provided.encode("utf-8"), expected.encode("utf-8")
        ):
            raise BMcoinsAPIException(
                detail="Invalid or missing internal sync secret.",
                code="FORBIDDEN",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        result = sync_silver_spot()
        payload = {
            "status": result.status,
            "provider": result.provider,
            "effective_price_usd_oz": result.effective_price_usd_oz,
            "cross_checked": result.cross_checked,
            "message": result.message,
        }
        http_status = (
            status.HTTP_503_SERVICE_UNAVAILABLE
            if result.status == "failed"
            else status.HTTP_200_OK
        )
        resp = Response(payload, status=http_status)
        resp["Cache-Control"] = "no-store"
        return resp
