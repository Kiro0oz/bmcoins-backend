"""Versioned API v1 URL routing."""
from django.urls import include, path

urlpatterns = [
    path("", include("apps.core.urls")),
    path("", include("apps.pricing.urls")),
    path("", include("apps.catalog.urls")),
    path("", include("apps.orders.urls")),
]
