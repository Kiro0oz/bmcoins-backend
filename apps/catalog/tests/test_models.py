"""Unit tests for apps.catalog models, hierarchy, statuses, tiers, media, and visibility."""
from decimal import Decimal
import tempfile

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase, override_settings

from apps.catalog.models import (
    Category,
    PriceTier,
    PricingModeChoices,
    Product,
    ProductHighlight,
    ProductImage,
    ProductStatusChoices,
    WeightUnitChoices,
)


def _tiny_gif(name="test.gif"):
    return SimpleUploadedFile(
        name,
        b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;",
        content_type="image/gif",
    )


class CategoryModelTests(TestCase):
    def test_hierarchy_max_depth_2_and_no_self_parent(self):
        parent = Category.objects.create(name="Silver Coins")
        child = Category.objects.create(name="American Eagles", parent=parent)
        self.assertEqual(child.slug, "american-eagles")

        # Self-parenting forbidden
        parent.parent = parent
        with self.assertRaises(ValidationError):
            parent.full_clean()

        # Depth 3 forbidden
        parent.parent = None
        grandchild = Category(name="Proof Eagles", parent=child)
        with self.assertRaises(ValidationError):
            grandchild.full_clean()

        # Moving a parent with children under another category forbidden
        other = Category.objects.create(name="Silver Bars")
        parent.parent = other
        with self.assertRaises(ValidationError):
            parent.full_clean()

    def test_delete_protected_when_products_or_children_exist(self):
        parent = Category.objects.create(name="Silver Coins")
        child = Category.objects.create(name="Maples", parent=parent)
        Product.objects.create(
            category=child,
            name="1 oz Maple",
            weight=Decimal("1.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9999"),
        )

        with self.assertRaises(ProtectedError):
            parent.delete()

        with self.assertRaises(ProtectedError):
            child.delete()


class ProductModelTests(TestCase):
    def setUp(self):
        self.root = Category.objects.create(
            name="Silver Coins",
            default_premium_fixed=Decimal("5.50"),
            default_premium_percent=Decimal("1.25"),
        )
        self.child = Category.objects.create(
            name="American Eagles",
            parent=self.root,
            default_premium_fixed=Decimal("6.00"),
            default_premium_percent=Decimal("0.00"),
        )

    def test_inherits_category_default_commission_and_normalizes_blank_sku(self):
        prod = Product.objects.create(
            category=self.child,
            sku="   ",
            name="1 oz American Silver Eagle",
            weight=Decimal("1.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9990"),
        )
        self.assertIsNone(prod.sku)
        self.assertEqual(prod.short_name, "1 oz American Silver Eagle")
        self.assertEqual(prod.premium_fixed, Decimal("6.00"))
        self.assertEqual(prod.premium_percent, Decimal("0.00"))
        self.assertEqual(prod.history.count(), 1)

    def test_is_orderable_matches_all_four_statuses(self):
        prod = Product.objects.create(
            category=self.child,
            name="Status Test Coin",
            weight=Decimal("1.0000"),
            status=ProductStatusChoices.IN_STOCK,
        )
        self.assertTrue(prod.is_orderable)

        prod.status = ProductStatusChoices.PRE_ORDER
        self.assertTrue(prod.is_orderable)

        prod.status = ProductStatusChoices.OUT_OF_STOCK
        self.assertFalse(prod.is_orderable)

        prod.status = ProductStatusChoices.COMING_SOON
        self.assertFalse(prod.is_orderable)

    def test_public_active_cascades_parent_and_child_visibility(self):
        p_child = Product.objects.create(
            category=self.child, name="Child Product", weight=Decimal("1.0000")
        )
        p_root = Product.objects.create(
            category=self.root, name="Root Product", weight=Decimal("1.0000")
        )
        self.assertEqual(Product.objects.public_active().count(), 2)

        # Deactivating child hides only child's product
        self.child.is_active = False
        self.child.save()
        self.assertQuerySetEqual(
            Product.objects.public_active(), [p_root], transform=lambda x: x
        )

        # Reactivate child, deactivate parent -> hides BOTH
        self.child.is_active = True
        self.child.save()
        self.root.is_active = False
        self.root.save()
        self.assertEqual(Product.objects.public_active().count(), 0)
        self.assertTrue(Product.objects.filter(pk=p_child.pk).exists())

    def test_manual_mode_validation_and_db_constraints(self):
        manual = Product(
            category=self.child,
            name="Rare Coin",
            weight=Decimal("1.0000"),
            pricing_mode=PricingModeChoices.MANUAL,
            manual_price=None,
        )
        with self.assertRaises(ValidationError):
            manual.full_clean()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Product.objects.create(
                    category=self.child,
                    name="Bad Purity",
                    weight=Decimal("1.0000"),
                    purity=Decimal("1.5000"),
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Product.objects.create(
                    category=self.child,
                    name="Bad Status",
                    weight=Decimal("1.0000"),
                    status="discontinued",
                )


class PriceTierMediaAndHighlightTests(TestCase):
    def setUp(self):
        self.cat = Category.objects.create(name="Silver Bars")
        self.prod = Product.objects.create(
            category=self.cat,
            name="10 oz Silver Bar",
            weight=Decimal("10.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9990"),
        )

    def test_overlapping_price_tiers_rejected(self):
        t1 = PriceTier.objects.create(
            product=self.prod, min_qty=1, max_qty=20, premium_fixed=Decimal("14.00")
        )
        t1.full_clean()

        overlap = PriceTier(
            product=self.prod, min_qty=15, max_qty=50, premium_fixed=Decimal("12.00")
        )
        with self.assertRaises(ValidationError):
            overlap.full_clean()

        valid_open = PriceTier(
            product=self.prod, min_qty=21, max_qty=None, premium_fixed=Decimal("11.00")
        )
        valid_open.full_clean()
        valid_open.save()

        # Overlapping an open-ended tier is rejected
        after_open = PriceTier(
            product=self.prod, min_qty=100, max_qty=200, premium_fixed=Decimal("9.00")
        )
        with self.assertRaises(ValidationError):
            after_open.full_clean()

    def test_price_tier_db_constraints(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PriceTier.objects.create(
                    product=self.prod, min_qty=10, max_qty=5, premium_fixed=Decimal("10.00")
                )

    @override_settings(MEDIA_ROOT=tempfile.gettempdir())
    def test_single_primary_image_per_product_and_highlights(self):
        ProductImage.objects.create(
            product=self.prod, image=_tiny_gif("a.gif"), is_primary=True
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ProductImage.objects.create(
                    product=self.prod, image=_tiny_gif("b.gif"), is_primary=True
                )

        # Non-primary secondary image is allowed
        ProductImage.objects.create(
            product=self.prod, image=_tiny_gif("c.gif"), is_primary=False, view_type="assay"
        )
        self.assertEqual(self.prod.images.count(), 2)

        ProductHighlight.objects.create(
            product=self.prod, text="10 Troy Oz .999 Fine Silver", sort_order=1
        )
        self.assertEqual(self.prod.highlights.count(), 1)
