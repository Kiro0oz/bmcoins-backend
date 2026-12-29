"""URL routing for order & quote endpoints."""
from django.urls import path

from .views import CartQuoteView, OrderCreateView

app_name = "orders"

urlpatterns = [
    path("cart/quote/", CartQuoteView.as_view(), name="cart-quote"),
    path("orders/", OrderCreateView.as_view(), name="order-create"),
]
