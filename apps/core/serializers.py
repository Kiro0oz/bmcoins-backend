"""Public serializers for core storefront config and customer reviews."""
from django.apps import apps
from rest_framework import serializers

from .models import CustomerReview, StoreSettings


class PublicStoreConfigSerializer(serializers.ModelSerializer):
    """Public storefront settings (strictly omits internal notification emails)."""

    price_lock_minutes = serializers.SerializerMethodField()

    class Meta:
        model = StoreSettings
        fields = [
            "brand_name",
            "whatsapp_number",
            "support_phone",
            "support_email",
            "price_lock_minutes",
            "checkout_disclaimer",
        ]

    def get_price_lock_minutes(self, obj: StoreSettings) -> int:
        # Read dynamically from PricingConfig once TASK-003 model exists; default 10 min.
        try:
            pricing_config_model = apps.get_model("pricing", "PricingConfig")
        except LookupError:
            return 10
        return pricing_config_model.get_solo().price_lock_minutes


class CustomerReviewSerializer(serializers.ModelSerializer):
    """Public testimonial serializer matching BM_coins CustomerReview TS type."""

    date = serializers.SerializerMethodField()

    class Meta:
        model = CustomerReview
        fields = [
            "id",
            "author",
            "location",
            "verified_product",
            "rating",
            "title",
            "comment",
            "date",
        ]

    def get_date(self, obj: CustomerReview) -> str:
        if obj.display_date:
            return obj.display_date
        return obj.created_at.strftime("%b %d, %Y")
