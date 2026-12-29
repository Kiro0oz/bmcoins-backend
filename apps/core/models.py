"""Reusable base models and core BMcoins models (StoreSettings, CustomerReview)."""
import re

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class TimeStampedModel(models.Model):
    """Abstract base model adding UTC created_at and updated_at timestamps."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SingletonModel(models.Model):
    """Abstract singleton model enforcing a single persisted row with pk=1."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(f"{self.__class__.__name__} is a singleton and cannot be deleted.")

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


def normalize_digits_only(raw_value: str) -> str:
    """Strip all non-digit characters for wa.me phone links."""
    return re.sub(r"\D", "", raw_value or "")


class StoreSettings(SingletonModel):
    """Global storefront configuration editable from Django Jazzmin Admin."""

    brand_name = models.CharField(max_length=120, default="BMcoins")
    whatsapp_number = models.CharField(
        max_length=20,
        default="15551234567",
        help_text="Digits only (with US country code, e.g. 15551234567). Used for wa.me links.",
    )
    support_phone = models.CharField(max_length=40, default="+1 (555) 123-4567")
    support_email = models.EmailField(default="desk@bmcoins.com")
    order_notification_emails = models.TextField(
        blank=True,
        default="",
        help_text="Internal comma-separated sales desk email recipients for Resend order alerts.",
    )
    send_customer_confirmation_email = models.BooleanField(default=True)
    checkout_disclaimer = models.TextField(
        default=(
            "Final price, insured shipping options, and applicable sales tax "
            "will be confirmed by our US sales desk."
        )
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "core_store_settings"
        verbose_name = "Store Settings"
        verbose_name_plural = "Store Settings"
        constraints = [
            models.CheckConstraint(
                condition=Q(id=1),
                name="core_store_settings_singleton_id_1",
            )
        ]

    def __str__(self) -> str:
        return f"{self.brand_name} Store Settings"

    def clean(self):
        super().clean()
        normalized = normalize_digits_only(self.whatsapp_number)
        if not normalized or len(normalized) < 10 or len(normalized) > 15:
            raise ValidationError(
                {"whatsapp_number": "Enter a valid phone number containing 10 to 15 digits."}
            )
        self.whatsapp_number = normalized

    def save(self, *args, **kwargs):
        self.whatsapp_number = normalize_digits_only(self.whatsapp_number)
        super().save(*args, **kwargs)

    def get_notification_email_list(self) -> list[str]:
        return [
            email.strip()
            for email in (self.order_notification_emails or "").split(",")
            if email.strip()
        ]


class CustomerReview(TimeStampedModel):
    """Verified customer testimonials displayed on the storefront."""

    author = models.CharField(max_length=100)
    location = models.CharField(max_length=120, blank=True, default="")
    verified_product = models.CharField(max_length=180, blank=True, default="")
    rating = models.PositiveSmallIntegerField(
        default=5,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    title = models.CharField(max_length=160)
    comment = models.TextField()
    display_date = models.CharField(
        max_length=60,
        blank=True,
        default="",
        help_text="Optional display label (e.g. '2 days ago'). Defaults to formatted created date.",
    )
    is_published = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "core_customer_review"
        verbose_name = "Customer Review"
        verbose_name_plural = "Customer Reviews"
        ordering = ["sort_order", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(rating__gte=1) & Q(rating__lte=5),
                name="core_customer_review_rating_1_to_5",
            )
        ]
        indexes = [
            models.Index(
                fields=["is_published", "sort_order", "-created_at"],
                name="idx_review_pub_sort_created",
            )
        ]

    def __str__(self) -> str:
        return f"{self.author} — {self.title} ({self.rating}/5)"
