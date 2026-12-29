"""URL routing for core endpoints."""
from django.urls import path

from .views import CustomerReviewListView, HealthCheckView, StoreConfigView

app_name = "core"

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health"),
    path("store/config/", StoreConfigView.as_view(), name="store-config"),
    path("reviews/", CustomerReviewListView.as_view(), name="reviews"),
]
