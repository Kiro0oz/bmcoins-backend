"""URL routing for custom Jazzmin Dashboard actions."""
from django.urls import path

from .views import refresh_spot_now, toggle_price_freeze

app_name = "dashboard"

urlpatterns = [
    path("refresh-spot/", refresh_spot_now, name="refresh-spot"),
    path("toggle-freeze/", toggle_price_freeze, name="toggle-freeze"),
]
