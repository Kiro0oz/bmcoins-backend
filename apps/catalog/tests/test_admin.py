"""Tests for Jazzmin Catalog Admin (Category/Product CRUD, bulk actions, export & preview)."""
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import (
    Category,
    PriceTier,
    Product,
    ProductStatusChoices,
    WeightUnitChoices,
)
from apps.pricing.models import PricingConfig, SpotPrice

User = get_user_model()


class CatalogAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="catalog_admin",
            email="admin@bmcoins.com",
            password="StrongPassword!123",
        )
        self.client.force_login(self.admin)

        self.parent_cat = Category.objects.create(
            name="Silver Coins",
            slug="silver-coins",
            default_premium_fixed=Decimal("3.50"),
            default_premium_percent=Decimal("1.00"),
            sort_order=1,
        )
        self.child_cat = Category.objects.create(
            name="American Eagles",
            slug="american-eagles",
            parent=self.parent_cat,
            default_premium_fixed=Decimal("4.00"),
            default_premium_percent=Decimal("0.00"),
            sort_order=2,
        )
        self.other_cat = Category.objects.create(
            name="Silver Bars",
            slug="silver-bars",
            default_premium_fixed=Decimal("2.00"),
            sort_order=3,
        )
        self.product = Product.objects.create(
            name="1 oz American Silver Eagle",
            short_name="1 oz Silver Eagle",
            slug="1-oz-silver-eagle",
            sku="ASE-1OZ",
            category=self.child_cat,
            weight=Decimal("1.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("4.50"),
            premium_percent=Decimal("0.00"),
            stock=100,
            status=ProductStatusChoices.IN_STOCK,
        )
        SpotPrice.objects.create(
            metal="XAG",
            price_usd_oz=Decimal("32.0000"),
            raw_price_usd_oz=Decimal("32.0000"),
            provider="GoldPrice.org",
            fetched_at=timezone.now(),
        )

    def test_category_changelist_and_change_form_render(self):
        res = self.client.get(reverse("admin:catalog_category_changelist"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Silver Coins")
        self.assertContains(res, "American Eagles")

        res_change = self.client.get(
            reverse("admin:catalog_category_change", args=[self.parent_cat.pk])
        )
        self.assertEqual(res_change.status_code, 200)
        self.assertContains(res_change, "Default Commission (Internal)")

    def test_category_delete_protected_does_not_500(self):
        res = self.client.post(
            reverse("admin:catalog_category_delete", args=[self.child_cat.pk]),
            {"post": "yes"},
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(Category.objects.filter(pk=self.child_cat.pk).exists())

    def test_product_changelist_displays_live_total_and_status_badge(self):
        # 1 oz * 0.999 * $32.00 = $31.97 melt + $4.50 = $36.47
        res = self.client.get(reverse("admin:catalog_product_changelist"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "1 oz Silver Eagle")
        self.assertContains(res, "$36.47")
        self.assertContains(res, "In Stock")

    def test_product_add_and_change_forms_include_preview_widget_and_js(self):
        res = self.client.get(
            reverse("admin:catalog_product_change", args=[self.product.pk])
        )
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "bm-price-preview-box")
        self.assertContains(res, "product_price_preview.js")
        self.assertContains(res, reverse("admin-pricing-preview"))

    def test_product_changelist_avoids_n_plus_one_queries(self):
        PricingConfig.get_solo()
        url = reverse("admin:catalog_product_changelist")
        # Baseline query count with 1 product
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx_one:
            res_one = self.client.get(url)
        self.assertEqual(res_one.status_code, 200)

        for idx in range(6):
            Product.objects.create(
                name=f"Bar {idx}",
                short_name=f"Bar {idx}",
                slug=f"bar-{idx}",
                sku=f"BAR-{idx}",
                category=self.other_cat,
                weight=Decimal("10.0000"),
                weight_unit=WeightUnitChoices.OZ,
                purity=Decimal("0.9990"),
                stock=10,
                status=ProductStatusChoices.IN_STOCK,
            )

        with CaptureQueriesContext(connection) as ctx_many:
            res_many = self.client.get(url)
        self.assertEqual(res_many.status_code, 200)
        self.assertEqual(len(ctx_many), len(ctx_one))

    def test_bulk_reassign_category_and_commission_deltas(self):
        url = reverse("admin:catalog_product_changelist")
        # Reassign category
        res = self.client.post(
            url,
            {
                "action": "reassign_category",
                "apply": "1",
                "_selected_action": [str(self.product.pk)],
                "category": str(self.other_cat.pk),
            },
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        self.product.refresh_from_db()
        self.assertEqual(self.product.category_id, self.other_cat.pk)

        # Adjust fixed commission by -$0.50
        self.client.post(
            url,
            {
                "action": "adjust_fixed_commission",
                "apply": "1",
                "_selected_action": [str(self.product.pk)],
                "delta": "-0.50",
            },
            follow=True,
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.premium_fixed, Decimal("4.00"))

        # Adjust percent commission by +2.50%
        self.client.post(
            url,
            {
                "action": "adjust_percent_commission",
                "apply": "1",
                "_selected_action": [str(self.product.pk)],
                "delta": "2.50",
            },
            follow=True,
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.premium_percent, Decimal("2.50"))

        # Set status coming_soon
        self.client.post(
            url,
            {
                "action": "set_coming_soon",
                "_selected_action": [str(self.product.pk)],
            },
            follow=True,
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.status, ProductStatusChoices.COMING_SOON)

    def test_csv_and_xlsx_export_endpoints(self):
        # django-import-export 4.4 uses SelectableFieldsExportForm requiring selected fields
        cases = [
            (
                "admin:catalog_category_export",
                {"resource": "0", "categoryresource_name": "on", "categoryresource_slug": "on"},
            ),
            (
                "admin:catalog_product_export",
                {"resource": "0", "productresource_name": "on", "productresource_slug": "on"},
            ),
        ]
        for name, extra in cases:
            url = reverse(name)
            res_csv = self.client.post(url, {"format": "0", **extra})
            self.assertEqual(res_csv.status_code, 200)
            self.assertIn("text/csv", res_csv["Content-Type"])

            res_xlsx = self.client.post(url, {"format": "1", **extra})
            self.assertEqual(res_xlsx.status_code, 200)
            self.assertIn("spreadsheetml", res_xlsx["Content-Type"])

    def test_price_tier_inline_rejects_overlapping_new_rows(self):
        url = reverse("admin:catalog_product_change", args=[self.product.pk])
        data = {
            "name": self.product.name,
            "short_name": self.product.short_name,
            "slug": self.product.slug,
            "sku": self.product.sku,
            "category": str(self.child_cat.pk),
            "metal": "XAG",
            "weight": "1.0000",
            "weight_unit": "oz",
            "purity": "0.9990",
            "pricing_mode": "live",
            "premium_fixed": "4.50",
            "premium_percent": "0.00",
            "stock": "100",
            "status": "in_stock",
            "is_active": "on",
            "sort_order": "0",
            "visual_type": "eagle-coin",
            "tiers-TOTAL_FORMS": "2",
            "tiers-INITIAL_FORMS": "0",
            "tiers-MIN_NUM_FORMS": "0",
            "tiers-MAX_NUM_FORMS": "1000",
            "tiers-0-min_qty": "1",
            "tiers-0-max_qty": "20",
            "tiers-0-premium_fixed": "4.50",
            "tiers-1-min_qty": "15",
            "tiers-1-max_qty": "50",
            "tiers-1-premium_fixed": "3.50",
            "images-TOTAL_FORMS": "0",
            "images-INITIAL_FORMS": "0",
            "images-MIN_NUM_FORMS": "0",
            "images-MAX_NUM_FORMS": "1000",
            "highlights-TOTAL_FORMS": "0",
            "highlights-INITIAL_FORMS": "0",
            "highlights-MIN_NUM_FORMS": "0",
            "highlights-MAX_NUM_FORMS": "1000",
        }
        res = self.client.post(url, data)
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "overlap")
        self.assertEqual(PriceTier.objects.filter(product=self.product).count(), 0)


class PricingPreviewEndpointTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="staff_preview",
            email="staff@bmcoins.com",
            password="StrongPassword!123",
            is_staff=True,
        )
        self.cat = Category.objects.create(
            name="Coins",
            slug="coins",
            default_premium_fixed=Decimal("3.00"),
            default_premium_percent=Decimal("2.00"),
        )
        SpotPrice.objects.create(
            metal="XAG",
            price_usd_oz=Decimal("32.0000"),
            raw_price_usd_oz=Decimal("32.0000"),
            provider="GoldPrice.org",
            fetched_at=timezone.now(),
        )
        cfg = PricingConfig.get_solo()
        cfg.global_markup_percent = Decimal("0.00")
        cfg.save()

    def test_unauthenticated_redirects_to_admin_login(self):
        res = self.client.post(
            reverse("admin-pricing-preview"),
            data=json.dumps({"weight": "1", "weight_unit": "oz", "purity": "0.999"}),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 302)
        self.assertIn("/admin/login/", res["Location"])

    def test_csrf_enforced(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.staff)
        res = csrf_client.post(
            reverse("admin-pricing-preview"),
            data=json.dumps({"weight": "1", "weight_unit": "oz", "purity": "0.999"}),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 403)

    def test_live_preview_inherits_category_commission_and_computes_exact_total(self):
        self.client.force_login(self.staff)
        # 1 oz * 0.999 * $32.00 = $31.97 melt
        # Inherited: $3.00 + 2% * $31.97 ($0.6394) = $35.6094 -> $35.61
        res = self.client.post(
            reverse("admin-pricing-preview"),
            data=json.dumps(
                {
                    "weight": "1",
                    "weight_unit": "oz",
                    "purity": "0.9990",
                    "pricing_mode": "live",
                    "premium_fixed": "",
                    "premium_percent": "",
                    "category_id": str(self.cat.pk),
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["meltValue"], "31.97")
        self.assertEqual(data["effectiveFixedCommission"], "3.00")
        self.assertEqual(data["effectivePercentCommission"], "2.00")
        self.assertEqual(data["unitPrice"], "35.61")
        self.assertEqual(data["commissionApplied"], "3.64")

    def test_manual_mode_and_validation_errors(self):
        self.client.force_login(self.staff)
        res = self.client.post(
            reverse("admin-pricing-preview"),
            data=json.dumps(
                {
                    "weight": "1",
                    "weight_unit": "oz",
                    "purity": "0.9990",
                    "pricing_mode": "manual",
                    "manual_price": "49.99",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["unitPrice"], "49.99")

        bad = self.client.post(
            reverse("admin-pricing-preview"),
            data=json.dumps({"weight": "0", "weight_unit": "oz", "purity": "0.999"}),
            content_type="application/json",
        )
        self.assertEqual(bad.status_code, 400)
