"""Public and internal OpenAPI serializers for apps.pricing."""
from rest_framework import serializers


class PublicSpotPriceSerializer(serializers.Serializer):
    """Storefront-safe spot quote (no raw price, offset, or global markup)."""

    metal = serializers.CharField()
    price_usd_oz = serializers.FloatField()
    price_usd_gram = serializers.FloatField()
    price_usd_kg = serializers.FloatField()
    previous_close = serializers.FloatField()
    open_24h = serializers.FloatField()
    high_24h = serializers.FloatField()
    low_24h = serializers.FloatField()
    change_usd = serializers.FloatField()
    change_percent = serializers.FloatField()
    provider = serializers.CharField()
    is_frozen = serializers.BooleanField()
    updated_at = serializers.IntegerField()


class PublicTierPriceSerializer(serializers.Serializer):
    min_qty = serializers.IntegerField()
    max_qty = serializers.IntegerField(allow_null=True)
    unit_price = serializers.FloatField()


class LiveProductPriceEntrySerializer(serializers.Serializer):
    unit_price = serializers.FloatField()
    status = serializers.CharField()
    is_orderable = serializers.BooleanField()
    tiers = PublicTierPriceSerializer(many=True)


class LivePricesResponseSerializer(serializers.Serializer):
    spot = PublicSpotPriceSerializer()
    products = serializers.DictField(child=LiveProductPriceEntrySerializer())


class SpotHistoryPointSerializer(serializers.Serializer):
    timestamp = serializers.IntegerField()
    label = serializers.CharField()
    price = serializers.FloatField()


class SpotHistoryResponseSerializer(serializers.Serializer):
    range = serializers.CharField()
    metal = serializers.CharField()
    points = SpotHistoryPointSerializer(many=True)


class InternalSyncResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    provider = serializers.CharField(allow_null=True)
    effective_price_usd_oz = serializers.DecimalField(
        max_digits=12, decimal_places=4, allow_null=True, coerce_to_string=False
    )
    cross_checked = serializers.BooleanField()
    message = serializers.CharField()
