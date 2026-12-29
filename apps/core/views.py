"""Core API views (health check, public store config, published reviews)."""
from django.db import DatabaseError, connection
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import CustomerReview, StoreSettings
from .serializers import CustomerReviewSerializer, PublicStoreConfigSerializer


class HealthResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    database = serializers.CharField()


class HealthCheckView(APIView):
    """Public liveness/readiness endpoint verifying database connectivity."""

    permission_classes = [AllowAny]
    throttle_classes = []

    @extend_schema(
        summary="Service & database health check",
        responses={200: HealthResponseSerializer, 503: HealthResponseSerializer},
        tags=["Core"],
    )
    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            payload = {"status": "ok", "database": "connected"}
            resp = Response(payload, status=status.HTTP_200_OK)
        except DatabaseError:
            payload = {"status": "error", "database": "unreachable"}
            resp = Response(payload, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        resp["Cache-Control"] = "no-store"
        return resp


class StoreConfigView(APIView):
    """Returns public BMcoins storefront configuration (cached 5 minutes)."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    @extend_schema(
        summary="Public storefront configuration",
        responses={200: PublicStoreConfigSerializer},
        tags=["Core"],
    )
    def get(self, request):
        settings_obj = StoreSettings.get_solo()
        serializer = PublicStoreConfigSerializer(settings_obj)
        resp = Response(serializer.data, status=status.HTTP_200_OK)
        resp["Cache-Control"] = "public, max-age=300, s-maxage=300"
        return resp


class CustomerReviewListView(ListAPIView):
    """Lists published customer reviews ordered by sort_order (cached 5 minutes)."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "reviews"
    serializer_class = CustomerReviewSerializer
    pagination_class = None

    def get_queryset(self):
        return CustomerReview.objects.filter(is_published=True).order_by(
            "sort_order", "-created_at"
        )

    @extend_schema(
        summary="List published customer reviews",
        responses={200: CustomerReviewSerializer(many=True)},
        tags=["Core"],
    )
    def list(self, request, *args, **kwargs):
        resp = super().list(request, *args, **kwargs)
        resp["Cache-Control"] = "public, max-age=300, s-maxage=300"
        return resp
