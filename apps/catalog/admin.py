"""Django Jazzmin ModelAdmin configuration for Categories and Silver Products."""
from decimal import Decimal

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.views.main import ChangeList
from django.core.exceptions import ValidationError
from django.db.models import Count, F, ProtectedError, Q, Value
from django.db.models.functions import Coalesce
from django.forms.models import BaseInlineFormSet
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.html import format_html
from import_export.admin import ImportExportModelAdmin
from simple_history.admin import SimpleHistoryAdmin

from apps.pricing.models import PricingConfig, SpotPrice
from apps.pricing.services.calculator import calculate_public_price

from .models import (
    Category,
    PriceTier,
    Product,
    ProductHighlight,
    ProductImage,
    ProductStatusChoices,
)
from .resources import CategoryResource, ProductResource

STATUS_BADGE_CLASSES = {
    ProductStatusChoices.IN_STOCK: "badge-success",
    ProductStatusChoices.PRE_ORDER: "badge-warning",
    ProductStatusChoices.OUT_OF_STOCK: "badge-danger",
    ProductStatusChoices.COMING_SOON: "badge-secondary",
}


# ---------------------------------------------------------------------------
# Bulk Action Intermediate Forms
# ---------------------------------------------------------------------------
class ReassignCategoryForm(forms.Form):
    category = forms.ModelChoiceField(
        queryset=Category.objects.select_related("parent").order_by("sort_order", "name"),
        label="Target Category",
        help_text="All selected silver products will be reassigned to this category.",
    )


class AdjustCommissionForm(forms.Form):
    delta = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        label="Adjustment Delta",
        help_text="Use positive values to increase or negative values (e.g. -0.50) to decrease.",
    )


# ---------------------------------------------------------------------------
# Inline Formsets & Inlines
# ---------------------------------------------------------------------------
class PriceTierInlineFormSet(BaseInlineFormSet):
    """Validate non-overlapping volume tier intervals across all submitted rows."""

    def clean(self):
        super().clean()
        if any(self.errors):
            return

        intervals = []
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            min_qty = form.cleaned_data.get("min_qty")
            max_qty = form.cleaned_data.get("max_qty")
            if min_qty is None:
                continue
            if max_qty is not None and max_qty < min_qty:
                raise ValidationError("Each tier's max_qty must be greater than or equal to min_qty.")
            intervals.append((min_qty, max_qty))

        intervals.sort(key=lambda pair: pair[0])
        for idx in range(len(intervals) - 1):
            cur_min, cur_max = intervals[idx]
            next_min, next_max = intervals[idx + 1]
            cur_end = cur_max if cur_max is not None else float("inf")
            if next_min <= cur_end:
                cur_label = f"{cur_min}-{cur_max or '∞'}"
                next_label = f"{next_min}-{next_max or '∞'}"
                raise ValidationError(
                    f"Volume tier intervals overlap: ({cur_label}) and ({next_label})."
                )


class PriceTierInline(admin.TabularInline):
    model = PriceTier
    formset = PriceTierInlineFormSet
    extra = 1
    fields = ("min_qty", "max_qty", "premium_fixed", "premium_percent")


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1
    fields = ("image_preview", "image", "view_type", "alt_text", "is_primary", "sort_order")
    readonly_fields = ("image_preview",)

    @admin.display(description="Preview")
    def image_preview(self, obj):
        if obj and obj.image:
            return format_html(
                '<img src="{}" style="height:48px;width:48px;object-fit:cover;border-radius:4px;" />',
                obj.image.url,
            )
        return "—"


class ProductHighlightInline(admin.TabularInline):
    model = ProductHighlight
    extra = 1
    fields = ("text", "sort_order")


# ---------------------------------------------------------------------------
# Category Admin
# ---------------------------------------------------------------------------
@admin.register(Category)
class CategoryAdmin(ImportExportModelAdmin):
    resource_class = CategoryResource
    list_display = (
        "indented_name",
        "slug",
        "default_premium_fixed",
        "default_premium_percent",
        "active_products_count",
        "sort_order",
        "is_active",
    )
    list_display_links = ("indented_name",)
    list_editable = ("sort_order", "is_active")
    list_filter = ("is_active", "parent")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("sort_order", "name")
    actions = ("activate_categories", "deactivate_categories")

    fieldsets = (
        (
            "General",
            {
                "fields": (
                    "name",
                    "slug",
                    "parent",
                    "description",
                    "badge",
                    "accent_label",
                    "sort_order",
                    "is_active",
                )
            },
        ),
        (
            "Default Commission (Internal)",
            {
                "description": (
                    "Private defaults inherited by newly created products in this category "
                    "when commission fields are left blank. Never exposed publicly."
                ),
                "fields": ("default_premium_fixed", "default_premium_percent"),
            },
        ),
        (
            "Media & SEO",
            {
                "fields": (
                    "image",
                    "visual_type",
                    "seo_title",
                    "seo_description",
                )
            },
        ),
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request).select_related("parent")
        return qs.annotate(
            direct_active_count=Count(
                "products",
                filter=Q(products__is_active=True),
                distinct=True,
            ),
            child_active_count=Count(
                "children__products",
                filter=Q(children__is_active=True, children__products__is_active=True),
                distinct=True,
            ),
        ).order_by(Coalesce("parent__sort_order", "sort_order"), "parent_id", "sort_order", "name")

    @admin.display(description="Category")
    def indented_name(self, obj):
        if obj.parent_id:
            return format_html('<span style="color:#6c757d;">&nbsp;&nbsp;&#8627;</span> {}', obj.name)
        return format_html("<strong>{}</strong>", obj.name)

    @admin.display(description="Active Products")
    def active_products_count(self, obj):
        return (getattr(obj, "direct_active_count", 0) or 0) + (
            getattr(obj, "child_active_count", 0) or 0
        )

    @admin.action(description="Activate selected categories")
    def activate_categories(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f"Activated {updated} category(ies).", messages.SUCCESS)

    @admin.action(description="Deactivate selected categories")
    def deactivate_categories(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f"Deactivated {updated} category(ies).", messages.WARNING)

    def delete_model(self, request, obj):
        try:
            super().delete_model(request, obj)
        except ProtectedError:
            self.message_user(
                request,
                f"Cannot delete '{obj.name}' while products or subcategories are still assigned to it. "
                "Reassign them first.",
                messages.ERROR,
            )


# ---------------------------------------------------------------------------
# Custom Thread-Safe ChangeList for Single-Query Live Pricing
# ---------------------------------------------------------------------------
class ProductChangeList(ChangeList):
    def get_results(self, request):
        super().get_results(request)
        spot = SpotPrice.objects.filter(metal="XAG").first()
        config = PricingConfig.get_solo()
        spot_oz = spot.price_usd_oz if spot is not None else None
        markup = config.global_markup_percent
        for obj in self.result_list:
            obj._bm_spot_oz = spot_oz
            obj._bm_global_markup = markup


# ---------------------------------------------------------------------------
# Silver Product Admin
# ---------------------------------------------------------------------------
@admin.register(Product)
class ProductAdmin(SimpleHistoryAdmin, ImportExportModelAdmin):
    resource_class = ProductResource
    inlines = (PriceTierInline, ProductImageInline, ProductHighlightInline)
    autocomplete_fields = ("category",)
    prepopulated_fields = {"slug": ("name",)}
    save_as = True

    list_display = (
        "thumbnail_preview",
        "short_name",
        "category",
        "weight_display",
        "purity",
        "pricing_mode",
        "computed_live_total",
        "stock",
        "colored_status",
        "is_featured",
        "is_best_seller",
        "is_active",
    )
    list_display_links = ("thumbnail_preview", "short_name")
    list_filter = (
        "category",
        "pricing_mode",
        "weight_unit",
        "status",
        "is_featured",
        "is_best_seller",
        "is_active",
        "brand",
    )
    search_fields = ("name", "short_name", "sku", "brand", "slug")
    readonly_fields = ("live_price_preview_box",)

    actions = (
        "reassign_category",
        "adjust_fixed_commission",
        "adjust_percent_commission",
        "mark_active",
        "mark_inactive",
        "set_in_stock",
        "set_out_of_stock",
        "set_coming_soon",
        "set_pre_order",
    )

    fieldsets = (
        (
            "General Info",
            {
                "fields": (
                    "name",
                    "short_name",
                    "slug",
                    "sku",
                    "category",
                    "brand",
                    "year",
                    "description",
                    ("is_featured", "is_best_seller", "is_active"),
                    "sort_order",
                )
            },
        ),
        (
            "Bullion Specs & Availability",
            {
                "fields": (
                    "metal",
                    ("weight", "weight_unit"),
                    "purity",
                    "diameter_or_dimensions",
                    ("stock", "status"),
                )
            },
        ),
        (
            "Admin Commission & Total Pricing",
            {
                "description": (
                    "Private commission rules — ONLY the computed final customer Total "
                    "is ever exposed on the storefront API."
                ),
                "fields": (
                    "pricing_mode",
                    ("premium_fixed", "premium_percent"),
                    "manual_price",
                    "live_price_preview_box",
                ),
            },
        ),
        (
            "Media & Highlights",
            {
                "fields": ("visual_type",),
            },
        ),
        (
            "SEO",
            {
                "fields": ("seo_title", "seo_description"),
            },
        ),
    )

    class Media:
        js = ("admin/js/product_price_preview.js",)

    def get_changelist(self, request, **kwargs):
        return ProductChangeList

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("category", "category__parent")
            .prefetch_related("tiers", "images")
        )

    @admin.display(description="Img")
    def thumbnail_preview(self, obj):
        images = list(obj.images.all())
        primary = next((img for img in images if img.is_primary), images[0] if images else None)
        if primary and primary.image:
            return format_html(
                '<img src="{}" style="height:38px;width:38px;object-fit:cover;border-radius:4px;" />',
                primary.image.url,
            )
        return format_html('<span class="badge badge-light text-muted">{}</span>', obj.visual_type)

    @admin.display(description="Weight", ordering="weight")
    def weight_display(self, obj):
        return f"{obj.weight.normalize()} {obj.weight_unit}"

    @admin.display(description="Live Total (USD)")
    def computed_live_total(self, obj):
        spot_oz = getattr(obj, "_bm_spot_oz", None)
        markup = getattr(obj, "_bm_global_markup", Decimal("0.00"))
        if obj.pricing_mode == "manual" and obj.manual_price is not None:
            quote = calculate_public_price(obj, spot_usd_oz=Decimal("0.00"), global_markup_percent=markup)
            return format_html('<strong class="bm-mono">${}</strong>', f"{quote.unit_price:,.2f}")
        if spot_oz is None:
            return format_html('<span class="text-muted">No spot</span>')
        quote = calculate_public_price(obj, spot_usd_oz=spot_oz, global_markup_percent=markup)
        return format_html('<strong class="bm-mono">${}</strong>', f"{quote.unit_price:,.2f}")

    @admin.display(description="Status", ordering="status")
    def colored_status(self, obj):
        css = STATUS_BADGE_CLASSES.get(obj.status, "badge-secondary")
        return format_html('<span class="badge {}">{}</span>', css, obj.get_status_display())

    @admin.display(description="Real-Time Total Price Preview (Admin Only)")
    def live_price_preview_box(self, obj):
        preview_url = reverse("admin-pricing-preview")
        return format_html(
            '<div id="bm-price-preview-box" data-preview-url="{}" '
            'style="background:#0b0d12;color:#e9edf2;padding:14px 18px;border-radius:6px;'
            'border:1px solid rgba(192,198,207,0.25);max-width:620px;">'
            '<div style="font-size:0.75rem;text-transform:uppercase;letter-spacing:0.08em;color:#c0c6cf;margin-bottom:8px;">'
            'Live Customer Total Preview (Qty 1)'
            '</div>'
            '<div class="row bm-mono">'
            '<div class="col-4"><small style="color:#9ca3af;">Silver Melt Value</small><div id="bm-preview-melt" style="font-size:1.15rem;font-weight:600;">—</div></div>'
            '<div class="col-4"><small style="color:#9ca3af;">Your Commission</small><div id="bm-preview-commission" style="font-size:1.15rem;font-weight:600;color:#fca5a5;">—</div></div>'
            '<div class="col-4"><small style="color:#86efac;">Final Customer Total</small><div id="bm-preview-total" style="font-size:1.3rem;font-weight:700;color:#86efac;">—</div></div>'
            '</div>'
            '<div id="bm-preview-meta" class="bm-mono" style="font-size:0.76rem;color:#c0c6cf;margin-top:8px;">'
            'Adjust weight, unit, purity, or commission fields to recalculate live.'
            '</div>'
            '<div id="bm-preview-error" style="display:none;color:#fca5a5;font-size:0.82rem;margin-top:6px;"></div>'
            '</div>',
            preview_url,
        )

    # -----------------------------------------------------------------------
    # Bulk Actions
    # -----------------------------------------------------------------------
    @admin.action(description="Reassign selected products to a Category…")
    def reassign_category(self, request, queryset):
        if "apply" in request.POST:
            form = ReassignCategoryForm(request.POST)
            if form.is_valid():
                target = form.cleaned_data["category"]
                count = queryset.update(category=target)
                self.message_user(
                    request,
                    f"Reassigned {count} product(s) to '{target}'.",
                    messages.SUCCESS,
                )
                return HttpResponseRedirect(request.get_full_path())
        else:
            form = ReassignCategoryForm()

        return render(
            request,
            "admin/catalog/bulk_action_form.html",
            {
                **self.admin_site.each_context(request),
                "title": "Reassign Category",
                "action_name": "reassign_category",
                "action_label": "Reassign Category",
                "form": form,
                "queryset": queryset,
                "opts": self.model._meta,
            },
        )

    @admin.action(description="Adjust Fixed Commission (±$X)…")
    def adjust_fixed_commission(self, request, queryset):
        if "apply" in request.POST:
            form = AdjustCommissionForm(request.POST)
            if form.is_valid():
                delta = form.cleaned_data["delta"]
                count = queryset.update(
                    premium_fixed=Coalesce(F("premium_fixed"), Value(Decimal("0.00"))) + delta
                )
                self.message_user(
                    request,
                    f"Adjusted fixed commission by ${delta:+.2f} on {count} product(s).",
                    messages.SUCCESS,
                )
                return HttpResponseRedirect(request.get_full_path())
        else:
            form = AdjustCommissionForm(initial={"delta": Decimal("0.50")})

        return render(
            request,
            "admin/catalog/bulk_action_form.html",
            {
                **self.admin_site.each_context(request),
                "title": "Adjust Fixed Commission ($)",
                "action_name": "adjust_fixed_commission",
                "action_label": "Apply Fixed Commission Delta",
                "form": form,
                "queryset": queryset,
                "opts": self.model._meta,
            },
        )

    @admin.action(description="Adjust Percent Commission (±X%%)…")
    def adjust_percent_commission(self, request, queryset):
        if "apply" in request.POST:
            form = AdjustCommissionForm(request.POST)
            if form.is_valid():
                delta = form.cleaned_data["delta"]
                count = queryset.update(
                    premium_percent=Coalesce(F("premium_percent"), Value(Decimal("0.00"))) + delta
                )
                self.message_user(
                    request,
                    f"Adjusted percent commission by {delta:+.2f}% on {count} product(s).",
                    messages.SUCCESS,
                )
                return HttpResponseRedirect(request.get_full_path())
        else:
            form = AdjustCommissionForm(initial={"delta": Decimal("1.00")})

        return render(
            request,
            "admin/catalog/bulk_action_form.html",
            {
                **self.admin_site.each_context(request),
                "title": "Adjust Percent Commission (%)",
                "action_name": "adjust_percent_commission",
                "action_label": "Apply Percent Commission Delta",
                "form": form,
                "queryset": queryset,
                "opts": self.model._meta,
            },
        )

    @admin.action(description="Mark selected products Active")
    def mark_active(self, request, queryset):
        count = queryset.update(is_active=True)
        self.message_user(request, f"Activated {count} product(s).", messages.SUCCESS)

    @admin.action(description="Mark selected products Inactive")
    def mark_inactive(self, request, queryset):
        count = queryset.update(is_active=False)
        self.message_user(request, f"Deactivated {count} product(s).", messages.WARNING)

    @admin.action(description="Set status: In Stock")
    def set_in_stock(self, request, queryset):
        count = queryset.update(status=ProductStatusChoices.IN_STOCK)
        self.message_user(request, f"Updated {count} product(s) to In Stock.", messages.SUCCESS)

    @admin.action(description="Set status: Out of Stock")
    def set_out_of_stock(self, request, queryset):
        count = queryset.update(status=ProductStatusChoices.OUT_OF_STOCK)
        self.message_user(request, f"Updated {count} product(s) to Out of Stock.", messages.WARNING)

    @admin.action(description="Set status: Coming Soon")
    def set_coming_soon(self, request, queryset):
        count = queryset.update(status=ProductStatusChoices.COMING_SOON)
        self.message_user(request, f"Updated {count} product(s) to Coming Soon.", messages.INFO)

    @admin.action(description="Set status: Pre-Order")
    def set_pre_order(self, request, queryset):
        count = queryset.update(status=ProductStatusChoices.PRE_ORDER)
        self.message_user(request, f"Updated {count} product(s) to Pre-Order.", messages.INFO)