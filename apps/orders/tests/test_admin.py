"""Tests for Jazzmin OrderAdmin, CustomerLeadAdmin, and PriceLockAdmin."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Category, Product, ProductStatusChoices, WeightUnitChoices
from apps.orders.models import (
    CustomerLead,
    EmailStatusChoices,
    Order,
    OrderItem,
    OrderStatusChoices,
    OrderStatusLog,
    PriceLock,
)
from apps.pricing.models import SpotPrice

User = get_user_model()


class OrdersAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="orders_admin",
            email="admin@bmcoins.com",
            password="StrongPassword!123",
        )
        self.client.force_login(self.admin)

        cat = Category.objects.create(name="Bars", slug="bars")
        self.product_ok = Product.objects.create(
            name="1 oz Bar",
            short_name="1 oz Bar",
            slug="1-oz-bar",
            sku="BAR-1",
            category=cat,
            weight=Decimal("1.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("3.00"),
            stock=10,
            status=ProductStatusChoices.IN_STOCK,
        )
        self.product_low = Product.objects.create(
            name="10 oz Bar",
            short_name="10 oz Bar",
            slug="10-oz-bar",
            sku="BAR-10",
            category=cat,
            weight=Decimal("10.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("15.00"),
            stock=1,
            status=ProductStatusChoices.IN_STOCK,
        )
        SpotPrice.objects.create(
            metal="XAG",
            price_usd_oz=Decimal("33.0000"),
            raw_price_usd_oz=Decimal("33.0000"),
            provider="GoldPrice.org",
            fetched_at=timezone.now(),
        )
        self.lead = CustomerLead.objects.create(
            first_name="Jane",
            last_name="Doe",
            phone="+15551112222",
            email="jane@example.com",
            state="FL",
            orders_count=1,
            total_estimated_usd=Decimal("105.00"),
            last_order_at=timezone.now(),
        )
        self.lock = PriceLock.objects.create(
            spot_price_usd_oz=Decimal("32.0000"),
            items_snapshot=[],
            subtotal_usd=Decimal("105.00"),
            expires_at=timezone.now() + timezone.timedelta(minutes=10),
            is_used=True,
        )
        self.order_ok = Order.objects.create(
            order_number="BM-20001",
            lead=self.lead,
            price_lock=self.lock,
            first_name="Jane",
            last_name="Doe",
            phone="+15551112222",
            email="jane@example.com",
            state="FL",
            status=OrderStatusChoices.NEW,
            spot_price_snapshot=Decimal("32.0000"),
            subtotal_snapshot=Decimal("105.00"),
            total_snapshot=Decimal("105.00"),
            email_status=EmailStatusChoices.FAILED,
            email_attempts=3,
        )
        OrderItem.objects.create(
            order=self.order_ok,
            product=self.product_ok,
            product_name_snapshot=self.product_ok.name,
            product_sku_snapshot=self.product_ok.sku,
            weight_snapshot=self.product_ok.weight,
            weight_unit_snapshot=self.product_ok.weight_unit,
            purity_snapshot=self.product_ok.purity,
            quantity=3,
            unit_price_snapshot=Decimal("35.00"),
            line_total_snapshot=Decimal("105.00"),
        )
        self.order_short = Order.objects.create(
            order_number="BM-20002",
            first_name="Tom",
            last_name="Short",
            phone="+15553334444",
            email="tom@example.com",
            state="CA",
            status=OrderStatusChoices.NEW,
            spot_price_snapshot=Decimal("32.0000"),
            subtotal_snapshot=Decimal("1005.00"),
            total_snapshot=Decimal("1005.00"),
        )
        OrderItem.objects.create(
            order=self.order_short,
            product=self.product_low,
            product_name_snapshot=self.product_low.name,
            product_sku_snapshot=self.product_low.sku,
            weight_snapshot=self.product_low.weight,
            weight_unit_snapshot=self.product_low.weight_unit,
            purity_snapshot=self.product_low.purity,
            quantity=3,
            unit_price_snapshot=Decimal("335.00"),
            line_total_snapshot=Decimal("1005.00"),
        )

    def test_order_changelist_and_detail_with_quick_actions_and_comparison(self):
        res_list = self.client.get(reverse("admin:orders_order_changelist"))
        self.assertEqual(res_list.status_code, 200)
        self.assertContains(res_list, "BM-20001")
        self.assertContains(res_list, "Jane Doe")

        res_detail = self.client.get(
            reverse("admin:orders_order_change", args=[self.order_ok.pk])
        )
        self.assertEqual(res_detail.status_code, 200)
        self.assertContains(res_detail, "WhatsApp Customer")
        self.assertContains(res_detail, "tel:+15551112222")
        self.assertContains(res_detail, "mailto:jane@example.com")
        self.assertContains(res_detail, "Spot @ Order → Live")

    def test_confirm_blocked_on_insufficient_stock_in_admin_form(self):
        url = reverse("admin:orders_order_change", args=[self.order_short.pk])
        res = self.client.post(
            url,
            {
                "status": OrderStatusChoices.CONFIRMED,
                "internal_notes": "Trying to confirm",
                "items-TOTAL_FORMS": "0",
                "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
                "status_logs-TOTAL_FORMS": "0",
                "status_logs-INITIAL_FORMS": "0",
                "status_logs-MIN_NUM_FORMS": "0",
                "status_logs-MAX_NUM_FORMS": "1000",
            },
        )
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "insufficient stock")
        self.order_short.refresh_from_db()
        self.product_low.refresh_from_db()
        self.assertEqual(self.order_short.status, OrderStatusChoices.NEW)
        self.assertFalse(self.order_short.stock_deducted)
        self.assertEqual(self.product_low.stock, 1)

    def test_confirm_deducts_stock_and_cancel_restores_stock_with_audit_log(self):
        url = reverse("admin:orders_order_change", args=[self.order_ok.pk])
        base_inline = {
            "items-TOTAL_FORMS": "0",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "status_logs-TOTAL_FORMS": "0",
            "status_logs-INITIAL_FORMS": "0",
            "status_logs-MIN_NUM_FORMS": "0",
            "status_logs-MAX_NUM_FORMS": "1000",
        }
        # Confirm order (deducts 3 from 10 -> 7)
        res = self.client.post(
            url,
            {"status": OrderStatusChoices.CONFIRMED, "internal_notes": "Called buyer", **base_inline},
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        self.order_ok.refresh_from_db()
        self.product_ok.refresh_from_db()
        self.assertEqual(self.order_ok.status, OrderStatusChoices.CONFIRMED)
        self.assertTrue(self.order_ok.stock_deducted)
        self.assertEqual(self.product_ok.stock, 7)

        # Cancel order (restores 3 -> 10)
        self.client.post(
            url,
            {"status": OrderStatusChoices.CANCELLED, "internal_notes": "Buyer cancelled", **base_inline},
            follow=True,
        )
        self.order_ok.refresh_from_db()
        self.product_ok.refresh_from_db()
        self.assertEqual(self.order_ok.status, OrderStatusChoices.CANCELLED)
        self.assertFalse(self.order_ok.stock_deducted)
        self.assertEqual(self.product_ok.stock, 10)
        self.assertEqual(OrderStatusLog.objects.filter(order=self.order_ok).count(), 2)

    def test_bulk_confirm_and_resend_email_and_export(self):
        url = reverse("admin:orders_order_changelist")
        # Bulk confirm both: ok succeeds, short is blocked
        res = self.client.post(
            url,
            {
                "action": "mark_confirmed",
                "_selected_action": [str(self.order_ok.pk), str(self.order_short.pk)],
            },
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        self.order_ok.refresh_from_db()
        self.order_short.refresh_from_db()
        self.assertEqual(self.order_ok.status, OrderStatusChoices.CONFIRMED)
        self.assertEqual(self.order_short.status, OrderStatusChoices.NEW)
        self.assertContains(res, "Blocked")

        # Bulk resend email resets email_status & attempts
        self.client.post(
            url,
            {
                "action": "resend_order_email",
                "_selected_action": [str(self.order_ok.pk)],
            },
            follow=True,
        )
        self.order_ok.refresh_from_db()
        self.assertEqual(self.order_ok.email_status, EmailStatusChoices.PENDING)
        self.assertEqual(self.order_ok.email_attempts, 0)

        # Export CSV
        res_csv = self.client.post(
            reverse("admin:orders_order_export"),
            {"format": "0", "resource": "0", "orderresource_order_number": "on"},
        )
        self.assertEqual(res_csv.status_code, 200)
        self.assertIn("text/csv", res_csv["Content-Type"])

    def test_customer_lead_and_pricelock_admins_render(self):
        res_lead = self.client.get(reverse("admin:orders_customerlead_changelist"))
        self.assertEqual(res_lead.status_code, 200)
        self.assertContains(res_lead, "Jane Doe")

        res_lock = self.client.get(reverse("admin:orders_pricelock_changelist"))
        self.assertEqual(res_lock.status_code, 200)
        self.assertContains(res_lock, "32.0000")
