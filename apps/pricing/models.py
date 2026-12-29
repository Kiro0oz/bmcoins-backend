"""Pricing engine database models: PricingConfig, SpotPrice, SpotPriceHistory."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from simple_history.models import HistoricalRecords

from apps.core.models import SingletonModel


class SpotProviderChoices(models.TextChoices):
    GOLDPRICE_ORG = "goldprice_org", "GoldPrice.org ASG (OTC Spot)"
    GOLD_API = "gold_api", "Gold-API.com (OTC Spot)"
    YAHOO_FINANCE = "yahoo_finance", "Yahoo Finance SI=F (Futures Backup)"
    MANUAL = "manual", "Manual Override"


class SpotResolutionChoices(models.TextChoices):
    ONE_MINUTE = "1m", "1 Minute"
    ONE_HOUR = "1h", "1 Hour"
    ONE_DAY = "1d", "1 Day"


class PricingConfig(SingletonModel):
    """Singleton configuration controlling live silver spot feeds, calibration, and freeze."""

    primary_provider = models.CharField(
        max_length=32,
        choices=SpotProviderChoices.choices,
        default=SpotProviderChoices.GOLDPRICE_ORG,
    )
    fallback_provider = models.CharField(
        max_length=32,
        choices=SpotProviderChoices.choices,
        default=SpotProviderChoices.GOLD_API,
    )
    tertiary_provider = models.CharField(
        max_length=32,
        choices=SpotProviderChoices.choices,
        default=SpotProviderChoices.YAHOO_FINANCE,
    )
    enable_cross_check = models.BooleanField(
        default=True,
        help_text="Cross-verify Primary OTC spot feed against Secondary feed on each tick.",
    )
    cross_check_tolerance_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("1.00"),
        validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(Decimal("25.00"))],
    )
    spot_offset_usd = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        default=Decimal("0.0000"),
        help_text="Optional USD/oz offset to calibrate displayed spot to dealer Ask benchmarks.",
    )
    refresh_interval_seconds = models.PositiveIntegerField(
        default=60,
        validators=[MinValueValidator(30)],
    )
    global_markup_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Private global percentage markup applied on top of all product totals.",
    )
    price_lock_minutes = models.PositiveIntegerField(
        default=10,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
    )
    max_single_tick_change_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("5.00"),
        validators=[MinValueValidator(Decimal("0.10")), MaxValueValidator(Decimal("50.00"))],
    )
    min_valid_spot_usd = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("5.00"),
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    max_valid_spot_usd = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("500.00"),
        validators=[MinValueValidator(Decimal("1.00"))],
    )
    max_consecutive_failures = models.PositiveIntegerField(
        default=5,
        validators=[MinValueValidator(1)],
    )
    is_frozen = models.BooleanField(default=False)
    freeze_reason = models.CharField(max_length=255, blank=True, default="")
    manual_spot_override_usd = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    allow_orders_during_freeze = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        db_table = "pricing_config"
        verbose_name = "Pricing Configuration"
        verbose_name_plural = "Pricing Configuration"
        constraints = [
            models.CheckConstraint(
                condition=Q(id=1),
                name="pricing_config_singleton_id_1",
            ),
            models.CheckConstraint(
                condition=Q(refresh_interval_seconds__gte=30),
                name="pricing_config_refresh_min_30s",
            ),
            models.CheckConstraint(
                condition=Q(price_lock_minutes__gte=1) & Q(price_lock_minutes__lte=60),
                name="pricing_config_lock_1_to_60m",
            ),
            models.CheckConstraint(
                condition=Q(min_valid_spot_usd__gt=0)
                & Q(max_valid_spot_usd__gt=F("min_valid_spot_usd")),
                name="pricing_config_valid_spot_bounds",
            ),
        ]

    def __str__(self) -> str:
        status = "FROZEN" if self.is_frozen else f"LIVE ({self.primary_provider})"
        return f"Pricing Config — {status}"

    def clean(self):
        super().clean()
        if self.min_valid_spot_usd is not None and self.max_valid_spot_usd is not None:
            if self.max_valid_spot_usd <= self.min_valid_spot_usd:
                raise ValidationError(
                    {"max_valid_spot_usd": "Must be strictly greater than min_valid_spot_usd."}
                )
        if self.primary_provider == SpotProviderChoices.MANUAL:
            if self.manual_spot_override_usd is None or self.manual_spot_override_usd <= 0:
                raise ValidationError(
                    {
                        "manual_spot_override_usd": (
                            "A positive override spot price is required when provider is 'manual'."
                        )
                    }
                )


class SpotPrice(models.Model):
    """Latest active spot price row per metal (XAG in v1)."""

    metal = models.CharField(max_length=10, unique=True, default="XAG")
    raw_price_usd_oz = models.DecimalField(max_digits=12, decimal_places=4)
    price_usd_oz = models.DecimalField(max_digits=12, decimal_places=4)
    previous_close = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True
    )
    open_24h = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True
    )
    high_24h = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True
    )
    low_24h = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True
    )
    change_usd = models.DecimalField(
        max_digits=12, decimal_places=4, default=Decimal("0.0000")
    )
    change_percent = models.DecimalField(
        max_digits=8, decimal_places=4, default=Decimal("0.0000")
    )
    provider = models.CharField(max_length=64, default="initial")
    cross_checked = models.BooleanField(default=False)
    consecutive_failures = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True, default="")
    fetched_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "pricing_spot_price"
        verbose_name = "Live Spot Price"
        verbose_name_plural = "Live Spot Prices"

    def __str__(self) -> str:
        return f"{self.metal}/USD ${self.price_usd_oz:.2f} ({self.provider})"


class SpotPriceHistory(models.Model):
    """Time-series spot quotes backing 24H / 1W / 1M / 1Y / 5Y charts."""

    metal = models.CharField(max_length=10, default="XAG")
    resolution = models.CharField(
        max_length=4,
        choices=SpotResolutionChoices.choices,
        default=SpotResolutionChoices.ONE_MINUTE,
    )
    price_usd_oz = models.DecimalField(max_digits=12, decimal_places=4)
    provider = models.CharField(max_length=64, default="initial")
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "pricing_spot_price_history"
        verbose_name = "Spot Price History"
        verbose_name_plural = "Spot Price History"
        ordering = ["-recorded_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(resolution__in=["1m", "1h", "1d"]),
                name="pricing_spot_history_valid_resolution",
            )
        ]
        indexes = [
            models.Index(
                fields=["metal", "resolution", "-recorded_at"],
                name="idx_spot_hist_lookup",
            )
        ]

    def __str__(self) -> str:
        return f"{self.metal} [{self.resolution}] ${self.price_usd_oz:.2f} @ {self.recorded_at:%Y-%m-%d %H:%M}"
