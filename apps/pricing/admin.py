"""Django Jazzmin ModelAdmin panels for PricingConfig, SpotPrice, and SpotPriceHistory."""
from django.contrib import admin, messages
from django.shortcuts import redirect
from django.urls import reverse
from simple_history.admin import SimpleHistoryAdmin

from apps.pricing.services.ingestion import sync_silver_spot

from .models import PricingConfig, SpotPrice, SpotPriceHistory


@admin.register(PricingConfig)
class PricingConfigAdmin(SimpleHistoryAdmin):
    fieldsets = (
        (
            "Spot Providers & Dual-Feed Cross-Check",
            {
                "fields": (
                    "primary_provider",
                    "fallback_provider",
                    "tertiary_provider",
                    ("enable_cross_check", "cross_check_tolerance_percent"),
                    "refresh_interval_seconds",
                )
            },
        ),
        (
            "Calibration, Markup & Checkout Locks (Private)",
            {
                "fields": (
                    "spot_offset_usd",
                    "global_markup_percent",
                    "price_lock_minutes",
                )
            },
        ),
        (
            "Safety Guardrails & Emergency Freeze",
            {
                "fields": (
                    ("min_valid_spot_usd", "max_valid_spot_usd"),
                    ("max_single_tick_change_percent", "max_consecutive_failures"),
                    ("is_frozen", "allow_orders_during_freeze"),
                    "freeze_reason",
                    "manual_spot_override_usd",
                )
            },
        ),
    )

    def has_add_permission(self, request):
        return not PricingConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        config = PricingConfig.get_solo()
        return redirect(reverse("admin:pricing_pricingconfig_change", args=[config.pk]))


@admin.register(SpotPrice)
class SpotPriceAdmin(admin.ModelAdmin):
    list_display = (
        "metal",
        "raw_price_usd_oz",
        "price_usd_oz",
        "change_usd",
        "change_percent",
        "provider",
        "cross_checked",
        "consecutive_failures",
        "fetched_at",
    )
    readonly_fields = (
        "metal",
        "raw_price_usd_oz",
        "price_usd_oz",
        "previous_close",
        "open_24h",
        "high_24h",
        "low_24h",
        "change_usd",
        "change_percent",
        "provider",
        "cross_checked",
        "consecutive_failures",
        "last_error",
        "fetched_at",
        "updated_at",
    )
    actions = ("fetch_spot_now",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="Fetch live silver spot now")
    def fetch_spot_now(self, request, queryset):
        if not (request.user.is_superuser or request.user.has_perm("pricing.change_pricingconfig")):
            self.message_user(
                request,
                "You do not have permission to trigger live spot refreshes.",
                messages.ERROR,
            )
            return
        result = sync_silver_spot()
        if result.status == "updated":
            self.message_user(
                request,
                f"Spot updated: ${result.effective_price_usd_oz:.2f}/oz via {result.provider}.",
                messages.SUCCESS,
            )
        elif result.status == "skipped_frozen":
            self.message_user(request, result.message, messages.WARNING)
        else:
            self.message_user(request, f"Spot fetch failed: {result.message}", messages.ERROR)


@admin.register(SpotPriceHistory)
class SpotPriceHistoryAdmin(admin.ModelAdmin):
    list_display = ("metal", "resolution", "price_usd_oz", "provider", "recorded_at")
    list_filter = ("resolution", "metal", "provider")
    date_hierarchy = "recorded_at"
    readonly_fields = ("metal", "resolution", "price_usd_oz", "provider", "recorded_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False