"""Unit and integration tests for Jazzmin branding, Overview KPIs, quick actions, and Axes."""
from decimal import Decimal
from unittest.mock import patch

from axes.models import AccessAttempt
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Category, Product, ProductStatusChoices, WeightUnitChoices
from apps.dashboard.services import get_dashboard_overview_context
from apps.orders.models import Order, OrderItem, OrderStatusChoices
from apps.pricing.models import PricingConfig, SpotPrice
from apps.pricing.services.ingestion import IngestionResult

User = get_user_model()


class DashboardOverviewTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        self.superuser = User.objects.create_superuser(
            username="owner",
            email="owner@bmcoins.com",
            password="StrongPassword!123",
        )
        self.manager = User.objects.create_user(
            username="manager",
            email="manager@bmcoins.com",
            password="StrongPassword!123",
            is_staff=True,
        )
        self.manager.groups.add(Group.objects.get(name="Store Manager"))

        self.sales_rep = User.objects.create_user(
            username="rep",
            email="rep@bmcoins.com",
            password="StrongPassword!123",
            is_staff=True,
        )
        self.sales_rep.groups.add(Group.objects.get(name="Sales Representative"))

    def _seed_sample_data(self):
        cat = Category.objects.create(name="Silver Bars", slug="silver-bars")
        prod_low = Product.objects.create(
            name="1 oz Silver Bar",
            short_name="1 oz Bar",
            slug="1-oz-silver-bar",
            sku="BAR-1OZ",
            category=cat,
            weight=Decimal("1.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9990"),
            stock=5,
            status=ProductStatusChoices.IN_STOCK,
            is_active=True,
        )
        Product.objects.create(
            name="10 oz Silver Bar",
            short_name="10 oz Bar",
            slug="10-oz-silver-bar",
            sku="BAR-10OZ",
            category=cat,
            weight=Decimal("10.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9990"),
            stock=25,
            status=ProductStatusChoices.IN_STOCK,
            is_active=True,
        )
        SpotPrice.objects.create(
            metal="XAG",
            price_usd_oz=Decimal("32.5000"),
            raw_price_usd_oz=Decimal("32.5000"),
            provider="GoldPrice.org",
            cross_checked=True,
            change_usd=Decimal("0.4500"),
            change_percent=Decimal("1.4000"),
            fetched_at=timezone.now(),
        )
        order_new = Order.objects.create(
            order_number="BM-10001",
            first_name="Alice",
            last_name="Buyer",
            phone="+15551234567",
            email="alice@example.com",
            state="NY",
            status=OrderStatusChoices.NEW,
            spot_price_snapshot=Decimal("32.5000"),
            subtotal_snapshot=Decimal("70.00"),
            total_snapshot=Decimal("70.00"),
        )
        OrderItem.objects.create(
            order=order_new,
            product=prod_low,
            product_name_snapshot=prod_low.name,
            product_sku_snapshot=prod_low.sku,
            weight_snapshot=prod_low.weight,
            weight_unit_snapshot=prod_low.weight_unit,
            purity_snapshot=prod_low.purity,
            quantity=2,
            unit_price_snapshot=Decimal("35.00"),
            line_total_snapshot=Decimal("70.00"),
        )
        Order.objects.create(
            order_number="BM-10002",
            first_name="Bob",
            last_name="Cancelled",
            phone="+15559876543",
            email="bob@example.com",
            state="TX",
            status=OrderStatusChoices.CANCELLED,
            spot_price_snapshot=Decimal("32.5000"),
            subtotal_snapshot=Decimal("500.00"),
            total_snapshot=Decimal("500.00"),
        )

    def test_admin_login_page_renders_branded_jazzmin(self):
        response = self.client.get(reverse("admin:login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "BMcoins")
        self.assertContains(response, "Welcome to BMcoins Bullion Desk")
        self.assertContains(response, "bmcoins-mark.svg")
        self.assertContains(response, "bmcoins_jazzmin.css")

    def test_overview_renders_cleanly_on_empty_database(self):
        self.client.force_login(self.superuser)
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No Spot Data")
        self.assertContains(response, "Spot Price Not Initialized")
        self.assertContains(response, "No orders yet.")

    def test_overview_kpis_and_spot_banner_states(self):
        self._seed_sample_data()
        ctx = get_dashboard_overview_context()

        self.assertTrue(ctx["spot"]["available"])
        self.assertEqual(ctx["spot"]["status_key"], "live")
        self.assertEqual(ctx["spot"]["price_oz"], Decimal("32.50"))
        self.assertEqual(ctx["kpis"]["new_orders_count"], 1)
        self.assertEqual(ctx["kpis"]["today_orders_count"], 1)
        self.assertEqual(ctx["kpis"]["today_orders_usd"], Decimal("70.00"))
        self.assertEqual(ctx["kpis"]["monthly_pipeline_usd"], Decimal("70.00"))
        self.assertEqual(ctx["kpis"]["active_products_count"], 2)
        self.assertEqual(ctx["kpis"]["low_stock_count"], 1)
        self.assertEqual(len(ctx["recent_orders"]), 2)

        # Fallback state
        SpotPrice.objects.filter(metal="XAG").update(provider="Gold-API.com")
        self.assertEqual(get_dashboard_overview_context()["spot"]["status_key"], "fallback")

        # Frozen state takes precedence over fallback
        cfg = PricingConfig.get_solo()
        cfg.is_frozen = True
        cfg.freeze_reason = "Market halt"
        cfg.save()
        frozen_ctx = get_dashboard_overview_context()
        self.assertEqual(frozen_ctx["spot"]["status_key"], "frozen")
        self.assertEqual(frozen_ctx["spot"]["status_label"], "Price Frozen")

        # Rendered page includes banner values, order row, and quick actions for superuser
        self.client.force_login(self.superuser)
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "$32.50")
        self.assertContains(response, "BM-10001")
        self.assertContains(response, "Price Freeze Active")
        self.assertContains(response, "Unfreeze Pricing")

    def test_sales_rep_does_not_see_pricing_control_buttons(self):
        self.client.force_login(self.sales_rep)
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Read-only spot monitor")
        self.assertNotContains(response, "Refresh Spot Now")
        self.assertNotContains(response, "Freeze Pricing")


class DashboardQuickActionTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        self.manager = User.objects.create_user(
            username="manager_qa",
            email="manager_qa@bmcoins.com",
            password="StrongPassword!123",
            is_staff=True,
        )
        self.manager.groups.add(Group.objects.get(name="Store Manager"))

        self.sales_rep = User.objects.create_user(
            username="rep_qa",
            email="rep_qa@bmcoins.com",
            password="StrongPassword!123",
            is_staff=True,
        )
        self.sales_rep.groups.add(Group.objects.get(name="Sales Representative"))

    def test_unauthenticated_redirects_to_admin_login(self):
        resp = self.client.post(reverse("dashboard:refresh-spot"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin/login/", resp["Location"])

        resp2 = self.client.post(reverse("dashboard:toggle-freeze"))
        self.assertEqual(resp2.status_code, 302)
        self.assertIn("/admin/login/", resp2["Location"])

    def test_get_method_not_allowed(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("dashboard:refresh-spot")).status_code, 405)
        self.assertEqual(self.client.get(reverse("dashboard:toggle-freeze")).status_code, 405)

    def test_sales_rep_forbidden_from_pricing_actions(self):
        self.client.force_login(self.sales_rep)
        self.assertEqual(self.client.post(reverse("dashboard:refresh-spot")).status_code, 403)
        self.assertEqual(self.client.post(reverse("dashboard:toggle-freeze")).status_code, 403)

    @patch("apps.dashboard.views.sync_silver_spot")
    def test_manager_can_refresh_spot_now(self, mock_sync):
        mock_sync.return_value = IngestionResult(
            status="updated",
            provider="GoldPrice.org",
            raw_price_usd_oz=Decimal("33.2500"),
            effective_price_usd_oz=Decimal("33.2500"),
            cross_checked=True,
            message="ok",
        )
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("dashboard:refresh-spot"), follow=True)
        self.assertEqual(resp.status_code, 200)
        mock_sync.assert_called_once()
        self.assertContains(resp, "$33.25/oz")
        self.assertContains(resp, "GoldPrice.org")

    def test_manager_can_toggle_price_freeze(self):
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("dashboard:toggle-freeze"), follow=True)
        self.assertEqual(resp.status_code, 200)
        cfg = PricingConfig.get_solo()
        self.assertTrue(cfg.is_frozen)
        self.assertIn("manager_qa", cfg.freeze_reason)

        resp2 = self.client.post(reverse("dashboard:toggle-freeze"), follow=True)
        self.assertEqual(resp2.status_code, 200)
        cfg.refresh_from_db()
        self.assertFalse(cfg.is_frozen)
        self.assertEqual(cfg.freeze_reason, "")


@override_settings(AXES_ENABLED=True, AXES_FAILURE_LIMIT=5, AXES_COOLOFF_TIME=0.5)
class AdminAxesLockoutTests(TestCase):
    def setUp(self):
        AccessAttempt.objects.all().delete()
        User.objects.create_superuser(
            username="axes_admin",
            email="axes@bmcoins.com",
            password="CorrectPassword!123",
        )

    def test_five_failed_admin_logins_trigger_403_lockout(self):
        login_url = reverse("admin:login")
        # Attempts 1..4 fail without lockout (200 re-render of login form)
        for _ in range(4):
            resp = self.client.post(
                login_url,
                {"username": "axes_admin", "password": "wrong-password"},
            )
            self.assertEqual(resp.status_code, 200)

        # 5th failure hits AXES_FAILURE_LIMIT=5 -> 403 lockout
        resp5 = self.client.post(
            login_url,
            {"username": "axes_admin", "password": "wrong-password"},
        )
        self.assertEqual(resp5.status_code, 403)

        # Even valid credentials remain locked out during cooloff
        resp6 = self.client.post(
            login_url,
            {"username": "axes_admin", "password": "CorrectPassword!123"},
        )
        self.assertEqual(resp6.status_code, 403)
