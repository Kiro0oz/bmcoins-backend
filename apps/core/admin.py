"""Django Jazzmin ModelAdmin panels for StoreSettings (Singleton) and CustomerReview."""
from django.contrib import admin
from django.shortcuts import redirect
from django.urls import reverse

from .models import CustomerReview, StoreSettings


@admin.register(StoreSettings)
class StoreSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        (
            "Storefront Identity & WhatsApp",
            {
                "fields": (
                    "brand_name",
                    "whatsapp_number",
                    "support_phone",
                    "support_email",
                )
            },
        ),
        (
            "Order Notifications (Resend)",
            {
                "fields": (
                    "order_notification_emails",
                    "send_customer_confirmation_email",
                )
            },
        ),
        (
            "Checkout Copy",
            {
                "fields": ("checkout_disclaimer",),
            },
        ),
    )

    def has_add_permission(self, request):
        return not StoreSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        settings_obj = StoreSettings.get_solo()
        return redirect(reverse("admin:core_storesettings_change", args=[settings_obj.pk]))


@admin.register(CustomerReview)
class CustomerReviewAdmin(admin.ModelAdmin):
    list_display = (
        "author",
        "title",
        "rating",
        "location",
        "verified_product",
        "is_published",
        "sort_order",
        "created_at",
    )
    list_editable = ("is_published", "sort_order")
    list_filter = ("is_published", "rating")
    search_fields = ("author", "title", "comment", "location", "verified_product")