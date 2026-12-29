"""3-tier RBAC permission matrix verification across Jazzmin Admin views."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.catalog.models import Category, Product, ProductStatusChoices, WeightUnitChoices
from apps.core.models import StoreSettings
from apps.orders.models import Order, OrderStatusChoices
from apps.pricing.models import PricingConfig

User = get_user_model()


class AdminRBACMatrixTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        self.config = PricingConfig.get_solo()
        self.settings = StoreSettings.get_solo()
        self.cat = Category.objects.create(name="Coins", slug="coins")
        self.product = Product.objects.create(
            name="1 oz Eagle",
            short_name="1 oz Eagle",
            slug="1-oz-eagle",
            sku="EAGLE-1",
            category=self.cat,
            weight=Decimal("1.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9990"),
            stock=10,
            status=ProductStatusChoices.IN_STOCK,
        )
        self.order = Order.objects.create(
            order_number="BM-30001",
            first_name="Alex",
            last_name="Buyer",
            phone="+15550001111",
            email="alex@example.com",
            state="NY",
            status=OrderStatusChoices.NEW,
            spot_price_snapshot=Decimal("32.0000"),
            subtotal_snapshot=Decimal("36.00"),
            total_snapshot=Decimal("36.00"),
        )

        self.manager = User.objects.create_user(
            username="rbac_manager",
            email="mgr@bmcoins.com",
            password="StrongPassword!123",
            is_staff=True,
        )
        self.manager.groups.add(Group.objects.get(name="Store Manager"))

        self.sales_rep = User.objects.create_user(
            username="rbac_rep",
            email="rep@bmcoins.com",
            password="StrongPassword!123",
            is_staff=True,
        )
        self.sales_rep.groups.add(Group.objects.get(name="Sales Representative"))

    def test_sales_rep_permissions(self):
        self.client.force_login(self.sales_rep)

        # Can view & edit orders (status, notes, assign)
        self.assertEqual(self.client.get(reverse("admin:orders_order_changelist")).status_code, 200)
        order_url = reverse("admin:orders_order_change", args=[self.order.pk])
        self.assertEqual(self.client.get(order_url).status_code, 200)
        res_edit = self.client.post(
            order_url,
            {
                "status": OrderStatusChoices.CONTACTED,
                "assigned_to": str(self.sales_rep.pk),
                "internal_notes": "Sent WhatsApp",
                "items-TOTAL_FORMS": "0",
                "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
                "status_logs-TOTAL_FORMS": "0",
                "status_logs-INITIAL_FORMS": "0",
                "status_logs-MIN_NUM_FORMS": "0",
                "status_logs-MAX_NUM_FORMS": "1000",
            },
            follow=True,
        )
        self.assertEqual(res_edit.status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatusChoices.CONTACTED)

        # Cannot delete orders
        self.assertEqual(
            self.client.get(reverse("admin:orders_order_delete", args=[self.order.pk])).status_code,
            403,
        )
        # Cannot edit PricingConfig (view OK, POST 403)
        cfg_url = reverse("admin:pricing_pricingconfig_change", args=[self.config.pk])
        self.assertEqual(self.client.get(cfg_url).status_code, 200)
        self.assertEqual(self.client.post(cfg_url, {"global_markup_percent": "99.00"}).status_code, 403)

        # Cannot access StoreSettings or Users/Groups or add Products
        self.assertEqual(
            self.client.get(reverse("admin:core_storesettings_change", args=[self.settings.pk])).status_code,
            403,
        )
        self.assertEqual(self.client.get(reverse("admin:catalog_product_add")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:auth_user_changelist")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:auth_group_changelist")).status_code, 403)

    def test_store_manager_permissions(self):
        self.client.force_login(self.manager)

        # Can manage catalog, pricing config, store settings, and view/edit orders
        self.assertEqual(self.client.get(reverse("admin:catalog_product_add")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:catalog_category_add")).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("admin:pricing_pricingconfig_change", args=[self.config.pk])).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("admin:core_storesettings_change", args=[self.settings.pk])).status_code,
            200,
        )
        self.assertEqual(self.client.get(reverse("admin:orders_order_changelist")).status_code, 200)

        # Cannot delete orders or manage Users/Groups
        self.assertEqual(
            self.client.get(reverse("admin:orders_order_delete", args=[self.order.pk])).status_code,
            403,
        )
        self.assertEqual(self.client.get(reverse("admin:auth_user_changelist")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:auth_group_changelist")).status_code, 403)
