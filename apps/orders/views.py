"""Orders API views: cart quoting (10-min PriceLock) and WhatsApp order creation."""
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.orders.serializers import (
    CartQuoteRequestSerializer,
    CartQuoteResponseSerializer,
    OrderCreateRequestSerializer,
    OrderCreateResponseSerializer,
)
from apps.orders.services.checkout import create_order
from apps.orders.services.quote import create_cart_quote


class CartQuoteView(APIView):
    """Computes authoritative server-side totals and issues a 10-minute PriceLock token."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "quote"

    @extend_schema(
        summary="Quote cart totals and issue a 10-minute PriceLock",
        request=CartQuoteRequestSerializer,
        responses={200: CartQuoteResponseSerializer, 400: dict, 503: dict},
        tags=["Orders"],
    )
    def post(self, request):
        serializer = CartQuoteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = create_cart_quote(serializer.validated_data["items"])
        resp = Response(payload, status=status.HTTP_200_OK)
        resp["Cache-Control"] = "no-store"
        return resp


class OrderCreateView(APIView):
    """Persists order snapshot first, upserts lead, and returns wa.me WhatsApp handoff URL."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "orders"

    @extend_schema(
        summary="Create bullion order request and return prefilled WhatsApp link",
        request=OrderCreateRequestSerializer,
        responses={201: OrderCreateResponseSerializer, 400: dict, 503: dict},
        tags=["Orders"],
    )
    def post(self, request):
        serializer = OrderCreateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        payload = create_order(
            lock_token=data.get("lock_token") or None,
            customer_data=data["customer"],
            raw_items=data["items"],
            accepted_terms=data["accepted_terms"],
        )
        resp = Response(payload, status=status.HTTP_201_CREATED)
        resp["Cache-Control"] = "no-store"
        return resp
