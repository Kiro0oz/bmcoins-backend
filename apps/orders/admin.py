"""Django Jazzmin ModelAdmin panels for Orders, Customer Leads, and Price Locks."""
from decimal import Decimal

from django import forms
from django.contrib import admin, messages
from django.db import transaction
from django.db.models import Count
from django.utils.html import format_html
from import_export.admin import ImportExportModelAdmin
from simple_history.admin import SimpleHistoryAdmin

from apps.catalog.models import ProductStatusChoices
from apps.orders.services.inventory import (
    DEDUCTION_STATUSES,
    InsufficientStockError,
    transition_order_status,
)
from apps.orders.services.notifications import requeue_order_email
from apps.orders.services.whatsapp import build_whatsapp_url, format_usd
from apps.pricing.models import PricingConfig, SpotPrice
from apps.pricing.services.calculator import calculate_public_price, round_usd

from .models import (
    CustomerLead,
    EmailStatusChoices,
    Order,
    OrderItem,
    OrderStatusChoices,
    OrderStatusLog,
    PriceLock,
)
from .resources import OrderResource

STATUS_BADGE_MAP = {
    OrderStatusChoices.NEW: "badge-danger",
    OrderStatusChoices.CONTACTED: "badge-info",
    OrderStatusChoices.CONFIRMED: "badge-primary",
    OrderStatusChoices.PAID: "badge-success",
    OrderStatusChoices.SHIPPED: "badge-secondary",
    OrderStatusChoices.DELIVERED: "badge-dark",
    OrderStatusChoices.CANCELLED: "badge-light",
}

EMAIL_BADGE_MAP = {
    EmailStatusChoices.PENDING: "badge-warning",
    EmailStatusChoices.SENT: "badge-success",
    EmailStatusChoices.FAILED: "badge-danger",
    EmailStatusChoices.SKIPPED_DEV: "badge-secondary",
}


# ---------------------------------------------------------------------------
# Order Admin Form (pre-validates stock shortfall before save)
# ---------------------------------------------------------------------------
class OrderAdminForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = "__all__"

    def clean_status(self):
        new_status = self.cleaned_data.get("status")
        if not self.instance or not self.instance.pk:
            return new_status
        if (
            new_status in DEDUCTION_STATUSES
            and new_status != self.instance.status
            and not self.instance.stock_deducted
        ):
            shortfalls = []
            qty_by_product: dict = {}
            products_by_id: dict = {}
            for item in self.instance.items.select_related("product").all():
                prod = item.product
                if prod is None or prod.status == ProductStatusChoices.PRE_ORDER:
                    continue
                qty_by_product[prod.id] = qty_by_product.get(prod.id, 0) + item.quantity
                products_by_id[prod.id] = prod
            for pid, req_qty in qty_by_product.items():
                prod = products_by_id[pid]
                if prod.stock < req_qty:
                    shortfalls.append(
                        f"{prod.short_name}: requested {req_qty}, available {prod.stock}"
                    )
            if shortfalls:
                raise forms.ValidationError(
                    "Cannot confirm order due to insufficient stock — " + "; ".join(shortfalls)
                )
        return new_status


# ---------------------------------------------------------------------------
# Read-only Inlines
# ---------------------------------------------------------------------------
class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    fields = (
        "product_name_snapshot",
        "product_sku_snapshot",
        "weight_snapshot",
        "weight_unit_snapshot",
        "purity_snapshot",
        "quantity",
        "unit_price_snapshot",
        "line_total_snapshot",
    )
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class OrderStatusLogInline(admin.TabularInline):
    model = OrderStatusLog
    extra = 0
    can_delete = False
    fields = ("from_status", "to_status", "changed_by", "note", "created_at")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# Order Admin
# ---------------------------------------------------------------------------
@admin.register(Order)
class OrderAdmin(SimpleHistoryAdmin, ImportExportModelAdmin):
    resource_class = OrderResource
    form = OrderAdminForm
    inlines = (OrderItemInline, OrderStatusLogInline)
    date_hierarchy = "created_at"
    search_fields = ("order_number", "first_name", "last_name", "phone", "email")
    list_filter = (
        "status",
        "email_status",
        "stock_deducted",
        "preferred_contact",
        "state",
        "assigned_to",
        "created_at",
    )
    list_display = (
        "order_number_bold",
        "customer_full_name_col",
        "phone",
        "state",
        "items_summary",
        "total_snapshot_col",
        "spot_snapshot_col",
        "colored_status",
        "stock_deducted",
        "email_status_badge",
        "assigned_to",
        "created_at",
    )
    actions = (
        "mark_contacted",
        "mark_confirmed",
        "mark_cancelled",
        "assign_to_me",
        "resend_order_email",
    )

    readonly_fields = (
        "quick_actions_bar",
        "price_comparison_panel",
        "order_number",
        "lead",
        "price_lock",
        "first_name",
        "last_name",
        "phone",
        "email",
        "city",
        "state",
        "preferred_contact",
        "customer_notes",
        "spot_price_snapshot",
        "global_markup_snapshot",
        "subtotal_snapshot",
        "total_snapshot",
        "whatsapp_message_snapshot",
        "stock_deducted",
        "stock_deducted_at",
        "email_status",
        "email_attempts",
        "email_last_error",
        "email_sent_at",
        "created_at",
        "updated_at",
    )

    fieldsets = (
        (
            "Sales Desk Actions & Workflow",
            {
                "fields": (
                    "quick_actions_bar",
                    "order_number",
                    ("status", "assigned_to"),
                    ("stock_deducted", "stock_deducted_at"),
                    "internal_notes",
                )
            },
        ),
        (
            "Price Comparison & Immutable Snapshots",
            {
                "fields": (
                    "price_comparison_panel",
                    ("spot_price_snapshot", "global_markup_snapshot"),
                    ("subtotal_snapshot", "total_snapshot"),
                    "price_lock",
                    "whatsapp_message_snapshot",
                )
            },
        ),
        (
            "Customer Contact",
            {
                "fields": (
                    "lead",
                    ("first_name", "last_name"),
                    ("phone", "email"),
                    ("city", "state"),
                    "preferred_contact",
                    "customer_notes",
                )
            },
        ),
        (
            "Email Outbox & Timestamps",
            {
                "fields": (
                    ("email_status", "email_attempts", "email_sent_at"),
                    "email_last_error",
                    ("created_at", "updated_at"),
                )
            },
        ),
    )

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("assigned_to", "lead", "price_lock")
            .annotate(items_count=Count("items"))
        )

    @admin.display(description="Order #", ordering="order_number")
    def order_number_bold(self, obj):
        return format_html('<strong class="bm-mono">{}</strong>', obj.order_number)

    @admin.display(description="Customer", ordering="last_name")
    def customer_full_name_col(self, obj):
        return obj.customer_full_name

    @admin.display(description="Items")
    def items_summary(self, obj):
        cnt = getattr(obj, "items_count", obj.items.count())
        return f"{cnt} line(s)"

    @admin.display(description="Total (USD)", ordering="total_snapshot")
    def total_snapshot_col(self, obj):
        return format_html('<strong class="bm-mono">${}</strong>', f"{obj.total_snapshot:,.2f}")

    @admin.display(description="Spot @ Order", ordering="spot_price_snapshot")
    def spot_snapshot_col(self, obj):
        return format_html('<span class="bm-mono text-muted">${}/oz</span>', f"{obj.spot_price_snapshot:,.2f}")

    @admin.display(description="Status", ordering="status")
    def colored_status(self, obj):
        css = STATUS_BADGE_MAP.get(obj.status, "badge-secondary")
        return format_html('<span class="badge {}">{}</span>', css, obj.get_status_display())

    @admin.display(description="Email", ordering="email_status")
    def email_status_badge(self, obj):
        css = EMAIL_BADGE_MAP.get(obj.email_status, "badge-secondary")
        return format_html('<span class="badge {}">{}</span>', css, obj.get_email_status_display())

    @admin.display(description="Quick Sales Desk Actions")
    def quick_actions_bar(self, obj):
        if not obj or not obj.pk:
            return "—"
        wa_url = build_whatsapp_url(
            obj.phone,
            f"Hi {obj.first_name}, regarding your BMcoins order #{obj.order_number}.",
        )
        return format_html(
            '<div class="d-flex flex-wrap" style="gap:8px;">'
            '<a href="{}" target="_blank" rel="noopener noreferrer" class="btn btn-sm btn-success">'
            '<i class="fab fa-whatsapp mr-1"></i>WhatsApp Customer</a>'
            '<a href="tel:{}" class="btn btn-sm btn-outline-primary">'
            '<i class="fas fa-phone mr-1"></i>Call Customer</a>'
            '<a href="mailto:{}?subject=BMcoins%20Order%20%23{}" class="btn btn-sm btn-outline-secondary">'
            '<i class="fas fa-envelope mr-1"></i>Email Customer</a>'
            '</div>',
            wa_url,
            obj.phone,
            obj.email,
            obj.order_number,
        )

    @admin.display(description="Live Spot vs. Order Snapshot")
    def price_comparison_panel(self, obj):
        if not obj or not obj.pk:
            return "—"
        spot = SpotPrice.objects.filter(metal="XAG").first()
        if spot is None:
            return "Current live silver spot not initialized."
        config = PricingConfig.get_solo()
        current_total = Decimal("0.00")
        for item in obj.items.select_related("product").prefetch_related("product__tiers"):
            if item.product is None:
                current_total += item.line_total_snapshot
                continue
            quote = calculate_public_price(
                product=item.product,
                spot_usd_oz=spot.price_usd_oz,
                quantity=item.quantity,
                global_markup_percent=config.global_markup_percent,
            )
            current_total += quote.unit_price * item.quantity
        current_total = round_usd(current_total)
        variance_usd = round_usd(current_total - obj.total_snapshot)
        variance_pct = (
            round_usd((variance_usd / obj.total_snapshot) * Decimal("100"))
            if obj.total_snapshot > 0
            else Decimal("0.00")
        )
        color = "#86efac" if variance_usd >= 0 else "#fca5a5"
        sign = "+" if variance_usd >= 0 else ""
        return format_html(
            '<div style="background:#0b0d12;color:#e9edf2;padding:12px 16px;border-radius:6px;max-width:680px;" class="bm-mono">'
            '<div class="row">'
            '<div class="col-4"><small style="color:#9ca3af;">Spot @ Order → Live</small>'
            '<div>{} → {}</div></div>'
            '<div class="col-4"><small style="color:#9ca3af;">Order Total → Live Value</small>'
            '<div>{} → {}</div></div>'
            '<div class="col-4"><small style="color:#9ca3af;">Variance</small>'
            '<div style="color:{};font-weight:700;">{}{} ({}{}%)</div></div>'
            '</div></div>',
            format_usd(obj.spot_price_snapshot),
            format_usd(spot.price_usd_oz),
            format_usd(obj.total_snapshot),
            format_usd(current_total),
            color,
            sign,
            format_usd(variance_usd),
            sign,
            f"{variance_pct:.2f}",
        )

    def save_model(self, request, obj, form, change):
        if not change:
            super().save_model(request, obj, form, change)
            return

        new_status = obj.status
        original_status = (
            Order.objects.filter(pk=obj.pk).values_list("status", flat=True).first()
            or new_status
        )
        # Keep DB status untouched during metadata save so transition_order_status owns it atomically
        obj.status = original_status
        super().save_model(request, obj, form, change)

        if new_status != original_status:
            try:
                transition_order_status(
                    obj,
                    new_status,
                    changed_by=request.user,
                    note="Status updated via Jazzmin Admin.",
                )
            except InsufficientStockError as exc:
                self.message_user(request, str(exc), messages.ERROR)

    @admin.action(description="Mark selected orders as Contacted")
    def mark_contacted(self, request, queryset):
        updated = 0
        for order in queryset:
            if order.status != OrderStatusChoices.CONTACTED:
                transition_order_status(
                    order,
                    OrderStatusChoices.CONTACTED,
                    changed_by=request.user,
                    note="Bulk marked Contacted.",
                )
                updated += 1
        self.message_user(request, f"Marked {updated} order(s) as Contacted.", messages.SUCCESS)

    @admin.action(description="Mark selected orders as Confirmed (deducts stock)")
    def mark_confirmed(self, request, queryset):
        confirmed = 0
        blocked = []
        for order in queryset:
            try:
                with transaction.atomic():
                    transition_order_status(
                        order,
                        OrderStatusChoices.CONFIRMED,
                        changed_by=request.user,
                        note="Bulk marked Confirmed.",
                    )
                    confirmed += 1
            except InsufficientStockError as exc:
                blocked.append(f"{order.order_number}: {exc.messages[0] if exc.messages else exc}")
        if confirmed:
            self.message_user(request, f"Confirmed {confirmed} order(s).", messages.SUCCESS)
        for err in blocked:
            self.message_user(request, f"Blocked — {err}", messages.ERROR)

    @admin.action(description="Mark selected orders as Cancelled (restores stock if deducted)")
    def mark_cancelled(self, request, queryset):
        cancelled = 0
        for order in queryset:
            if order.status != OrderStatusChoices.CANCELLED:
                transition_order_status(
                    order,
                    OrderStatusChoices.CANCELLED,
                    changed_by=request.user,
                    note="Bulk cancelled via Jazzmin Admin.",
                )
                cancelled += 1
        self.message_user(request, f"Cancelled {cancelled} order(s).", messages.WARNING)

    @admin.action(description="Assign selected orders to me")
    def assign_to_me(self, request, queryset):
        count = queryset.update(assigned_to=request.user)
        self.message_user(request, f"Assigned {count} order(s) to {request.user.get_username()}.", messages.SUCCESS)

    @admin.action(description="Resend Order Email Notification (requeue outbox)")
    def resend_order_email(self, request, queryset):
        for order in queryset:
            requeue_order_email(order)
        self.message_user(
            request,
            f"Requeued email notifications for {queryset.count()} order(s).",
            messages.SUCCESS,
        )


# ---------------------------------------------------------------------------
# Customer Lead Admin
# ---------------------------------------------------------------------------
@admin.register(CustomerLead)
class CustomerLeadAdmin(admin.ModelAdmin):
    list_display = (
        "full_name",
        "phone",
        "email",
        "state",
        "orders_count",
        "lifetime_value_col",
        "last_order_at",
        "quick_contact",
    )
    list_filter = ("state",)
    search_fields = ("first_name", "last_name", "phone", "email")
    readonly_fields = (
        "first_name",
        "last_name",
        "phone",
        "email",
        "city",
        "state",
        "orders_count",
        "total_estimated_usd",
        "last_order_at",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    @admin.display(description="Customer", ordering="last_name")
    def full_name(self, obj):
        return f"{obj.first_name} {obj.last_name}".strip()

    @admin.display(description="Lifetime USD", ordering="total_estimated_usd")
    def lifetime_value_col(self, obj):
        return format_html('<strong class="bm-mono">${}</strong>', f"{obj.total_estimated_usd:,.2f}")

    @admin.display(description="Contact")
    def quick_contact(self, obj):
        wa_url = build_whatsapp_url(obj.phone, f"Hi {obj.first_name}, reaching out from BMcoins.")
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer" class="btn btn-xs btn-success mr-1">'
            '<i class="fab fa-whatsapp"></i></a>'
            '<a href="tel:{}" class="btn btn-xs btn-outline-primary"><i class="fas fa-phone"></i></a>',
            wa_url,
            obj.phone,
        )


# ---------------------------------------------------------------------------
# Price Lock Admin (Strictly Read-Only Audit Log)
# ---------------------------------------------------------------------------
@admin.register(PriceLock)
class PriceLockAdmin(admin.ModelAdmin):
    list_display = (
        "token",
        "spot_price_usd_oz",
        "subtotal_usd",
        "is_used",
        "expires_at",
        "created_at",
    )
    list_filter = ("is_used",)
    search_fields = ("token",)
    readonly_fields = (
        "token",
        "spot_price_usd_oz",
        "global_markup_percent",
        "items_snapshot",
        "subtotal_usd",
        "expires_at",
        "is_used",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False