"""Idempotency and data-parity tests for seed_bmcoins and setup_roles commands."""
from io import StringIO

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase

from apps.catalog.models import Category, PriceTier, Product, ProductHighlight
from apps.core.models import CustomerReview, StoreSettings
from apps.pricing.models import PricingConfig, SpotPrice


class SeedAndRolesCommandsTests(TestCase):
    def test_seed_bmcoins_counts_and_idempotency(self):
        call_command("seed_bmcoins", stdout=StringIO())
        first_counts = (
            StoreSettings.objects.count(),
            PricingConfig.objects.count(),
            SpotPrice.objects.count(),
            Category.objects.count(),
            Category.objects.filter(parent__isnull=True).count(),
            Category.objects.filter(parent__isnull=False).count(),
            Product.objects.count(),
            PriceTier.objects.count(),
            ProductHighlight.objects.count(),
            CustomerReview.objects.count(),
        )
        self.assertEqual(first_counts, (1, 1, 1, 11, 4, 7, 8, 29, 24, 3))

        # Re-run to verify 100% idempotency
        call_command("seed_bmcoins", stdout=StringIO())
        second_counts = (
            StoreSettings.objects.count(),
            PricingConfig.objects.count(),
            SpotPrice.objects.count(),
            Category.objects.count(),
            Category.objects.filter(parent__isnull=True).count(),
            Category.objects.filter(parent__isnull=False).count(),
            Product.objects.count(),
            PriceTier.objects.count(),
            ProductHighlight.objects.count(),
            CustomerReview.objects.count(),
        )
        self.assertEqual(first_counts, second_counts)

    def test_setup_roles_permissions_and_idempotency(self):
        call_command("setup_roles", stdout=StringIO())
        call_command("setup_roles", stdout=StringIO())

        manager = Group.objects.get(name="Store Manager")
        sales = Group.objects.get(name="Sales Representative")

        manager_codenames = set(manager.permissions.values_list("codename", flat=True))
        sales_codenames = set(sales.permissions.values_list("codename", flat=True))

        # Manager: full catalog CRUD, pricing config change, NO order delete, NO user perms
        self.assertIn("add_product", manager_codenames)
        self.assertIn("delete_category", manager_codenames)
        self.assertIn("change_pricingconfig", manager_codenames)
        self.assertNotIn("delete_order", manager_codenames)
        self.assertNotIn("add_user", manager_codenames)

        # Sales: view catalog/pricing, change order status, NO pricing/product change, NO store settings
        self.assertIn("view_product", sales_codenames)
        self.assertNotIn("change_product", sales_codenames)
        self.assertNotIn("change_pricingconfig", sales_codenames)
        self.assertNotIn("change_storesettings", sales_codenames)
        self.assertIn("view_order", sales_codenames)
        self.assertIn("change_order", sales_codenames)
        self.assertNotIn("delete_order", sales_codenames)
