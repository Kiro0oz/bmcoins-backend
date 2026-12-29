"""URL routing for pricing endpoints."""
from django.urls import path

from .views import (
    InternalSpotSyncView,
    LivePricesView,
    SpotCurrentView,
    SpotHistoryView,
)

app_name = "pricing"

urlpatterns = [
    path("spot/current/", SpotCurrentView.as_view(), name="spot-current"),
    path("prices/live/", LivePricesView.as_view(), name="prices-live"),
    path("spot/history/", SpotHistoryView.as_view(), name="spot-history"),
    path("internal/spot/sync/", InternalSpotSyncView.as_view(), name="internal-spot-sync"),
]
