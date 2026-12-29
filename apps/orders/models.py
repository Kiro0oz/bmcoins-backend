"""Orders domain models: PriceLock, CustomerLead, Order, OrderItem, OrderStatusLog."""
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from simple_history.models import HistoricalRecords

from apps.core.models import TimeStampedModel


class OrderStatusChoices(models.TextChoices):
    NEW = "new", "New"
    CONTACTED = "contacted", "Contacted"
    CONFIRMED = "confirmed", "Confirmed"
    PAID = "paid", "Paid"
    SHIPPED = "shipped", "Shipped"
    DELIVERED = "delivered", "Delivered"
    CANCELLED = "cancelled", "Cancelled"


class PreferredContactChoices(models.TextChoices):
    WHATSAPP = "whatsapp", "WhatsApp"
    PHONE = "phone", "Phone Call"
    EMAIL = "email", "Email"


class EmailStatusChoices(models.TextChoices):
    PENDING = "pending", "Pending"
    SENT = "sent", "Sent"
    FAILED = "failed", "Failed"
    SKIPPED_DEV = "skipped_dev", "Skipped (Dev)"


class PriceLock(models.Model):
    """Short-lived server-issued quote locking spot & product totals for checkout."""

    token = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    spot_price_usd_oz = models.DecimalField(max_digits=12, decimal_places=4)
    global_markup_percent = models.DecimalField(
        max_digits=6, decimal_places=2, default=Decimal("0.00")
    )
    items_snapshot = models.JSONField(default=list)
    subtotal_usd = models.DecimalField(max_digits=12, decimal_places=2)
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "orders_price_lock"
        verbose_name = "Price Lock"
        verbose_name_plural = "Price Locks"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["is_used", "expires_at"], name="idx_lock_cleanup"),
        ]

    def __str__(self) -> str:
        state = "USED" if self.is_used else "ACTIVE"
        return f"Lock {str(self.token)[:8]} (${self.subtotal_usd:.2f}, {state})"


class CustomerLead(TimeStampedModel):
    """CRM lead record aggregated automatically from guest WhatsApp orders."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    phone = models.CharField(max_length=32)
    email = models.EmailField()
    state = models.CharField(max_length=16, blank=True, default="")
    city = models.CharField(max_length=100, blank=True, default="")
    orders_count = models.PositiveIntegerField(default=0)
    total_estimated_usd = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    last_order_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "orders_customer_lead"
        verbose_name = "Customer Lead"
        verbose_name_plural = "Customer Leads"
        ordering = ["-last_order_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                name="uniq_customer_lead_email_lower",
            )
        ]
        indexes = [
            models.Index(fields=["-last_order_at"], name="idx_lead_last_order"),
        ]

    def __str__(self) -> str:
        return f"{self.first_name} {self.last_name} ({self.email})"

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)


class Order(TimeStampedModel):
    """Persisted guest bullion order request with immutable price snapshots."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order_number = models.CharField(max_length=32, unique=True)
    lead = models.ForeignKey(
        CustomerLead,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
    )
    price_lock = models.OneToOneField(
        PriceLock,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order",
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_orders",
    )

    # Customer Contact
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    phone = models.CharField(max_length=32)
    email = models.EmailField()
    state = models.CharField(max_length=16, blank=True, default="")
    city = models.CharField(max_length=100, blank=True, default="")
    preferred_contact = models.CharField(
        max_length=16,
        choices=PreferredContactChoices.choices,
        default=PreferredContactChoices.WHATSAPP,
    )
    customer_notes = models.TextField(blank=True, default="")
    internal_notes = models.TextField(blank=True, default="")

    # Workflow & Snapshots
    status = models.CharField(
        max_length=20,
        choices=OrderStatusChoices.choices,
        default=OrderStatusChoices.NEW,
    )
    spot_price_snapshot = models.DecimalField(max_digits=12, decimal_places=4)
    global_markup_snapshot = models.DecimalField(
        max_digits=6, decimal_places=2, default=Decimal("0.00")
    )
    subtotal_snapshot = models.DecimalField(max_digits=12, decimal_places=2)
    total_snapshot = models.DecimalField(max_digits=12, decimal_places=2)
    whatsapp_message_snapshot = models.TextField(blank=True, default="")

    # Post-Confirmation Stock Deduction State
    stock_deducted = models.BooleanField(default=False)
    stock_deducted_at = models.DateTimeField(null=True, blank=True)

    # Transactional Outbox (Resend Emails)
    email_status = models.CharField(
        max_length=16,
        choices=EmailStatusChoices.choices,
        default=EmailStatusChoices.PENDING,
    )
    email_attempts = models.PositiveSmallIntegerField(default=0)
    email_last_error = models.TextField(blank=True, default="")
    email_sent_at = models.DateTimeField(null=True, blank=True)

    history = HistoricalRecords()

    class Meta:
        db_table = "orders_order"
        verbose_name = "Order"
        verbose_name_plural = "Orders"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "new",
                        "contacted",
                        "confirmed",
                        "paid",
                        "shipped",
                        "delivered",
                        "cancelled",
                    ]
                ),
                name="orders_order_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(preferred_contact__in=["whatsapp", "phone", "email"]),
                name="orders_order_valid_preferred_contact",
            ),
            models.CheckConstraint(
                condition=Q(
                    email_status__in=["pending", "sent", "failed", "skipped_dev"]
                ),
                name="orders_order_valid_email_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "-created_at"],
                name="idx_order_status_created",
            ),
            models.Index(
                fields=["email_status", "email_attempts"],
                condition=Q(email_status="pending"),
                name="idx_order_email_outbox",
            ),
            models.Index(
                fields=["assigned_to", "status"],
                name="idx_order_assigned",
            ),
            models.Index(
                fields=["email"],
                name="idx_order_email",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.order_number} — {self.first_name} {self.last_name} (${self.total_snapshot:.2f})"

    @property
    def customer_full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)


class OrderItem(models.Model):
    """Immutable line-item snapshot attached to an Order."""

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
    )
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
    )
    product_name_snapshot = models.CharField(max_length=180)
    product_sku_snapshot = models.CharField(max_length=64, blank=True, default="")
    weight_snapshot = models.DecimalField(max_digits=10, decimal_places=4)
    weight_unit_snapshot = models.CharField(max_length=4)
    purity_snapshot = models.DecimalField(max_digits=6, decimal_places=4)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    # Internal accounting snapshots (NEVER exposed in public APIs / customer emails)
    melt_value_snapshot = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    commission_applied_snapshot = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )

    unit_price_snapshot = models.DecimalField(max_digits=12, decimal_places=2)
    line_total_snapshot = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        db_table = "orders_order_item"
        verbose_name = "Order Item"
        verbose_name_plural = "Order Items"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1),
                name="orders_order_item_qty_gte_1",
            )
        ]

    def __str__(self) -> str:
        return f"{self.quantity} × {self.product_name_snapshot} @ ${self.unit_price_snapshot:.2f}"


class OrderStatusLog(models.Model):
    """Chronological audit trail of Order status transitions."""

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="status_logs",
    )
    from_status = models.CharField(max_length=20, blank=True, default="")
    to_status = models.CharField(max_length=20)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_status_changes",
    )
    note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "orders_order_status_log"
        verbose_name = "Order Status Log"
        verbose_name_plural = "Order Status Logs"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["order", "-created_at"], name="idx_order_log_created"),
        ]

    def __str__(self) -> str:
        return f"{self.order.order_number}: {self.from_status or 'NEW'} → {self.to_status}"
