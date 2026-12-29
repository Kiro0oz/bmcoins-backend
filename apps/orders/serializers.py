"""Serializers for cart quoting, PriceLock, and WhatsApp order creation."""
from rest_framework import serializers

from apps.orders.models import PreferredContactChoices


class CartItemInputSerializer(serializers.Serializer):
    product_id = serializers.CharField()
    quantity = serializers.IntegerField(min_value=1, max_value=10_000)


class CartQuoteRequestSerializer(serializers.Serializer):
    items = CartItemInputSerializer(many=True, allow_empty=False)


class CartQuoteItemResponseSerializer(serializers.Serializer):
    product_id = serializers.CharField()
    short_name = serializers.CharField()
    quantity = serializers.IntegerField()
    unit_price = serializers.FloatField()
    tier_label = serializers.CharField(allow_null=True)
    line_total = serializers.FloatField()


class CartQuoteResponseSerializer(serializers.Serializer):
    lock_token = serializers.CharField()
    expires_at = serializers.DateTimeField()
    lock_duration_seconds = serializers.IntegerField()
    spot_price_usd_oz = serializers.FloatField()
    items = CartQuoteItemResponseSerializer(many=True)
    subtotal_usd = serializers.FloatField()


class OrderCustomerInputSerializer(serializers.Serializer):
    first_name = serializers.CharField(min_length=1, max_length=80)
    last_name = serializers.CharField(min_length=1, max_length=80)
    phone = serializers.CharField(min_length=7, max_length=32)
    email = serializers.EmailField()
    state = serializers.CharField(max_length=16, required=False, allow_blank=True, default="")
    city = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    preferred_contact = serializers.ChoiceField(
        choices=PreferredContactChoices.choices,
        required=False,
        default=PreferredContactChoices.WHATSAPP,
    )
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class OrderCreateRequestSerializer(serializers.Serializer):
    lock_token = serializers.CharField(required=False, allow_null=True, allow_blank=True, default=None)
    customer = OrderCustomerInputSerializer()
    accepted_terms = serializers.BooleanField()
    items = CartItemInputSerializer(many=True, allow_empty=False)


class OrderItemResponseSerializer(serializers.Serializer):
    product_id = serializers.CharField()
    product_name = serializers.CharField()
    quantity = serializers.IntegerField()
    unit_price = serializers.FloatField()
    line_total = serializers.FloatField()


class OrderCreateResponseSerializer(serializers.Serializer):
    order_number = serializers.CharField()
    status = serializers.CharField()
    spot_price_snapshot = serializers.FloatField()
    total_snapshot = serializers.FloatField()
    created_at = serializers.DateTimeField()
    price_lock_applied = serializers.BooleanField()
    items = OrderItemResponseSerializer(many=True)
    whatsapp_message = serializers.CharField()
    whatsapp_url = serializers.CharField()
