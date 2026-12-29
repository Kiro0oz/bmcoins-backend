"""Catalog database models: Category, Product, PriceTier, ProductImage, ProductHighlight."""
import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils.text import slugify
from simple_history.models import HistoricalRecords

from apps.core.models import TimeStampedModel


class WeightUnitChoices(models.TextChoices):
    OZ = "oz", "Troy Ounce (oz)"
    GRAM = "g", "Gram (g)"
    KG = "kg", "Kilogram (kg)"


class PricingModeChoices(models.TextChoices):
    LIVE = "live", "Live Spot-Indexed"
    MANUAL = "manual", "Manual Fixed Price"


class ProductStatusChoices(models.TextChoices):
    IN_STOCK = "in_stock", "In Stock"
    OUT_OF_STOCK = "out_of_stock", "Out of Stock"
    COMING_SOON = "coming_soon", "Coming Soon"
    PRE_ORDER = "pre_order", "Pre-Order"


class BullionVisualChoices(models.TextChoices):
    EAGLE_COIN = "eagle-coin", "Eagle Coin"
    MAPLE_COIN = "maple-coin", "Maple Coin"
    BRITANNIA_COIN = "britannia-coin", "Britannia Coin"
    BUFFALO_ROUND = "buffalo-round", "Buffalo Round"
    JUNK_SILVER = "junk-silver", "Junk Silver"
    BAR_1OZ = "bar-1oz", "1 oz Bar"
    BAR_10OZ = "bar-10oz", "10 oz Bar"
    BAR_100G = "bar-100g", "100 g Bar"
    BAR_1KG = "bar-1kg", "1 kg Bar"
    BAR_100OZ = "bar-100oz", "100 oz Bar"


class ImageViewChoices(models.TextChoices):
    OBVERSE = "obverse", "Obverse"
    REVERSE = "reverse", "Reverse"
    ASSAY = "assay", "Assay Certificate"
    PACKAGING = "packaging", "Packaging"
    GALLERY = "gallery", "Gallery"


class Category(TimeStampedModel):
    """Dynamic 2-level hierarchical bullion category (Parent -> Child)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    description = models.TextField(blank=True, default="")
    badge = models.CharField(max_length=60, blank=True, default="")
    accent_label = models.CharField(max_length=60, blank=True, default="")
    visual_type = models.CharField(
        max_length=32,
        choices=BullionVisualChoices.choices,
        default=BullionVisualChoices.EAGLE_COIN,
    )
    image = models.ImageField(upload_to="categories/", null=True, blank=True)

    # Internal default commission inherited by newly created products (NEVER public)
    default_premium_fixed = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    default_premium_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("0.00"),
    )

    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    seo_title = models.CharField(max_length=160, blank=True, default="")
    seo_description = models.TextField(blank=True, default="")

    class Meta:
        db_table = "catalog_category"
        verbose_name = "Category"
        verbose_name_plural = "Categories"
        ordering = ["sort_order", "name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(parent__isnull=True) | ~Q(parent=F("id")),
                name="catalog_category_no_self_parent",
            )
        ]
        indexes = [
            models.Index(
                fields=["is_active", "parent", "sort_order"],
                name="idx_cat_active_sort",
            )
        ]

    def __str__(self) -> str:
        if self.parent_id and self.parent:
            return f"{self.parent.name} → {self.name}"
        return self.name

    def clean(self):
        super().clean()
        if self.parent_id:
            if self.parent_id == self.id:
                raise ValidationError({"parent": "A category cannot be its own parent."})
            parent = self.parent
            if parent and parent.parent_id is not None:
                raise ValidationError(
                    {"parent": "Maximum category depth is 2 levels (Parent → Child)."}
                )
            if self.pk and Category.objects.filter(parent_id=self.pk).exists():
                raise ValidationError(
                    {
                        "parent": (
                            "Cannot move a category that already has subcategories "
                            "under another parent (max depth 2)."
                        )
                    }
                )

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)


class ProductQuerySet(models.QuerySet):
    def public_active(self):
        """Return only active products under active categories and active parents."""
        return self.filter(
            is_active=True,
            category__is_active=True,
        ).exclude(
            category__parent__is_active=False,
        )


class Product(TimeStampedModel):
    """Silver bullion product assigned to exactly one Category."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products",
    )
    sku = models.CharField(max_length=64, unique=True, null=True, blank=True)
    name = models.CharField(max_length=180)
    short_name = models.CharField(max_length=120, blank=True, default="")
    slug = models.SlugField(max_length=200, unique=True, blank=True)
    description = models.TextField(blank=True, default="")
    metal = models.CharField(max_length=10, default="XAG")
    brand = models.CharField(max_length=120, blank=True, default="")
    year = models.CharField(max_length=32, blank=True, default="")

    # Exact bullion specs
    weight = models.DecimalField(
        max_digits=10,
        decimal_places=4,
        validators=[MinValueValidator(Decimal("0.0001"))],
    )
    weight_unit = models.CharField(
        max_length=4,
        choices=WeightUnitChoices.choices,
        default=WeightUnitChoices.OZ,
    )
    purity = models.DecimalField(
        max_digits=6,
        decimal_places=4,
        default=Decimal("0.9990"),
        validators=[
            MinValueValidator(Decimal("0.0001")),
            MaxValueValidator(Decimal("1.0000")),
        ],
    )
    diameter_or_dimensions = models.CharField(max_length=120, blank=True, default="")

    # Private Admin commission & pricing settings (NEVER serialized publicly)
    pricing_mode = models.CharField(
        max_length=16,
        choices=PricingModeChoices.choices,
        default=PricingModeChoices.LIVE,
    )
    premium_fixed = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Private fixed USD commission. Blank inherits category default on creation.",
    )
    premium_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Private % commission on melt value. Blank inherits category default on creation.",
    )
    manual_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )

    # Inventory & Availability
    stock = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=20,
        choices=ProductStatusChoices.choices,
        default=ProductStatusChoices.IN_STOCK,
    )
    is_featured = models.BooleanField(default=False)
    is_best_seller = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    visual_type = models.CharField(
        max_length=32,
        choices=BullionVisualChoices.choices,
        default=BullionVisualChoices.EAGLE_COIN,
    )
    seo_title = models.CharField(max_length=160, blank=True, default="")
    seo_description = models.TextField(blank=True, default="")

    objects = ProductQuerySet.as_manager()
    history = HistoricalRecords()

    class Meta:
        db_table = "catalog_product"
        verbose_name = "Silver Product"
        verbose_name_plural = "Silver Products"
        ordering = ["sort_order", "name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(weight__gt=0),
                name="catalog_product_weight_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(weight_unit__in=["oz", "g", "kg"]),
                name="catalog_product_valid_weight_unit",
            ),
            models.CheckConstraint(
                condition=Q(purity__gt=0) & Q(purity__lte=Decimal("1.0000")),
                name="catalog_product_valid_purity",
            ),
            models.CheckConstraint(
                condition=Q(pricing_mode__in=["live", "manual"]),
                name="catalog_product_valid_pricing_mode",
            ),
            models.CheckConstraint(
                condition=Q(stock__gte=0),
                name="catalog_product_stock_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=["in_stock", "out_of_stock", "coming_soon", "pre_order"]
                ),
                name="catalog_product_valid_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["is_active", "category", "sort_order"],
                name="idx_prod_public_cat",
            ),
            models.Index(
                fields=["is_active", "status"],
                name="idx_prod_status",
            ),
            models.Index(
                fields=["is_active", "is_featured", "is_best_seller"],
                name="idx_prod_featured",
            ),
        ]

    def __str__(self) -> str:
        return self.short_name or self.name

    @property
    def is_orderable(self) -> bool:
        return self.status in {
            ProductStatusChoices.IN_STOCK,
            ProductStatusChoices.PRE_ORDER,
        }

    def clean(self):
        super().clean()
        if self.pricing_mode == PricingModeChoices.MANUAL:
            if self.manual_price is None or self.manual_price <= 0:
                raise ValidationError(
                    {
                        "manual_price": (
                            "A positive manual price is required when pricing_mode is 'manual'."
                        )
                    }
                )

    def save(self, *args, **kwargs):
        if self.sku is not None and self.sku.strip() == "":
            self.sku = None
        if not self.short_name:
            self.short_name = self.name[:120]
        if not self.slug:
            self.slug = slugify(self.name)
        if self.premium_fixed is None:
            self.premium_fixed = (
                self.category.default_premium_fixed
                if self.category_id
                else Decimal("0.00")
            )
        if self.premium_percent is None:
            self.premium_percent = (
                self.category.default_premium_percent
                if self.category_id
                else Decimal("0.00")
            )
        super().save(*args, **kwargs)


class PriceTier(models.Model):
    """Volume-based private commission break for a silver product."""

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="tiers",
    )
    min_qty = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    max_qty = models.PositiveIntegerField(null=True, blank=True)
    premium_fixed = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    premium_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
    )

    class Meta:
        db_table = "catalog_price_tier"
        verbose_name = "Price Tier"
        verbose_name_plural = "Price Tiers"
        ordering = ["min_qty"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "min_qty"],
                name="uniq_price_tier_product_min_qty",
            ),
            models.CheckConstraint(
                condition=Q(min_qty__gte=1),
                name="catalog_price_tier_min_qty_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(max_qty__isnull=True) | Q(max_qty__gte=F("min_qty")),
                name="catalog_price_tier_max_gte_min",
            ),
        ]

    def __str__(self) -> str:
        hi = self.max_qty if self.max_qty is not None else "+"
        return f"{self.product} ({self.min_qty}–{hi})"

    def clean(self):
        super().clean()
        if self.max_qty is not None and self.min_qty is not None and self.max_qty < self.min_qty:
            raise ValidationError({"max_qty": "max_qty must be >= min_qty."})
        if not self.product_id or self.min_qty is None:
            return

        siblings = PriceTier.objects.filter(product_id=self.product_id)
        if self.pk:
            siblings = siblings.exclude(pk=self.pk)

        cur_end = self.max_qty if self.max_qty is not None else float("inf")
        for other in siblings:
            other_end = other.max_qty if other.max_qty is not None else float("inf")
            if self.min_qty <= other_end and other.min_qty <= cur_end:
                other_label = f"{other.min_qty}-{other.max_qty or '∞'}"
                raise ValidationError(
                    f"Tier interval overlaps with existing tier ({other_label})."
                )


class ProductImage(models.Model):
    """Product gallery image with single-primary constraint per product."""

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(upload_to="products/")
    alt_text = models.CharField(max_length=180, blank=True, default="")
    view_type = models.CharField(
        max_length=20,
        choices=ImageViewChoices.choices,
        default=ImageViewChoices.OBVERSE,
    )
    is_primary = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_product_image"
        verbose_name = "Product Image"
        verbose_name_plural = "Product Images"
        ordering = ["-is_primary", "sort_order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["product"],
                condition=Q(is_primary=True),
                name="uniq_primary_image_per_product",
            )
        ]

    def __str__(self) -> str:
        return f"{self.product} — {self.view_type}"


class ProductHighlight(models.Model):
    """Short bullet selling points displayed on product pages."""

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="highlights",
    )
    text = models.CharField(max_length=200)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_product_highlight"
        verbose_name = "Product Highlight"
        verbose_name_plural = "Product Highlights"
        ordering = ["sort_order", "id"]

    def __str__(self) -> str:
        return f"{self.product}: {self.text}"
