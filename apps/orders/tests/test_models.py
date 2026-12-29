"""Unit tests for apps.orders models, constraints, snapshots, and indexes."""
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.catalog.models import Category, Product
from apps.orders.models import (
    CustomerLead,
    EmailStatusChoices,
    Order,
    OrderItem,
    OrderStatusChoices,
    OrderStatusLog,
    PreferredContactChoices,
    PriceLock,
)


class OrdersModelTests(TestCase):
    def setUp(self):
        self.cat = Category.objects.create(name="Silver Coins")
        self.product = Product.objects.create(
            category=self.cat,
            sku="BM-TEST-1OZ",
            name="1 oz Silver Test Coin",
            weight=Decimal("1.0000"),
            purity=Decimal("0.9990"),
        )

    def test_customer_lead_case_insensitive_unique_email(self):
        lead = CustomerLead.objects.create(
            first_name="John",
            last_name="Smith",
            phone="+15559876543",
            email="John.Smith@Example.COM",
            state="TX",
            city="Austin",
        )
        self.assertEqual(lead.email, "john.smith@example.com")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CustomerLead.objects.bulk_create(
                    [
                        CustomerLead(
                            first_name="Dup",
                            last_name="User",
                            phone="+15550000000",
                            email="JOHN.SMITH@EXAMPLE.COM",
                        )
                    ]
                )

    def test_order_defaults_and_item_snapshot_survives_product_delete(self):
        lock = PriceLock.objects.create(
            spot_price_usd_oz=Decimal("32.1400"),
            items_snapshot=[{"productId": str(self.product.id), "quantity": 2}],
            subtotal_usd=Decimal("76.22"),
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        order = Order.objects.create(
            order_number="BM-10001",
            price_lock=lock,
            first_name="Jane",
            last_name="Doe",
            phone="+15551112222",
            email="Jane@Example.com",
            spot_price_snapshot=Decimal("32.1400"),
            subtotal_snapshot=Decimal("76.22"),
            total_snapshot=Decimal("76.22"),
        )
        self.assertEqual(order.email, "jane@example.com")
        self.assertEqual(order.status, OrderStatusChoices.NEW)
        self.assertFalse(order.stock_deducted)
        self.assertEqual(order.email_status, EmailStatusChoices.PENDING)
        self.assertEqual(order.preferred_contact, PreferredContactChoices.WHATSAPP)
        self.assertEqual(order.history.count(), 1)

        item = OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name_snapshot=self.product.name,
            product_sku_snapshot=self.product.sku,
            weight_snapshot=self.product.weight,
            weight_unit_snapshot=self.product.weight_unit,
            purity_snapshot=self.product.purity,
            quantity=2,
            melt_value_snapshot=Decimal("32.11"),
            commission_applied_snapshot=Decimal("6.00"),
            unit_price_snapshot=Decimal("38.11"),
            line_total_snapshot=Decimal("76.22"),
        )

        # Deleting the product must NOT delete historical OrderItem snapshots
        self.product.delete()
        item.refresh_from_db()
        self.assertIsNone(item.product)
        self.assertEqual(item.product_name_snapshot, "1 oz Silver Test Coin")
        self.assertEqual(item.line_total_snapshot, Decimal("76.22"))

        log = OrderStatusLog.objects.create(
            order=order,
            from_status="",
            to_status=OrderStatusChoices.NEW,
            note="Initial creation",
        )
        self.assertIn("BM-10001", str(log))

    def test_order_and_item_db_check_constraints(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Order.objects.create(
                    order_number="BM-BAD-1",
                    first_name="A",
                    last_name="B",
                    phone="+15551112222",
                    email="a@example.com",
                    status="invalid_status",
                    spot_price_snapshot=Decimal("32.0000"),
                    subtotal_snapshot=Decimal("10.00"),
                    total_snapshot=Decimal("10.00"),
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Order.objects.create(
                    order_number="BM-BAD-2",
                    first_name="A",
                    last_name="B",
                    phone="+15551112222",
                    email="a@example.com",
                    email_status="bounced",
                    spot_price_snapshot=Decimal("32.0000"),
                    subtotal_snapshot=Decimal("10.00"),
                    total_snapshot=Decimal("10.00"),
                )

        order = Order.objects.create(
            order_number="BM-10002",
            first_name="A",
            last_name="B",
            phone="+15551112222",
            email="a@example.com",
            spot_price_snapshot=Decimal("32.0000"),
            subtotal_snapshot=Decimal("10.00"),
            total_snapshot=Decimal("10.00"),
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                OrderItem.objects.create(
                    order=order,
                    product_name_snapshot="Zero Qty",
                    weight_snapshot=Decimal("1.0000"),
                    weight_unit_snapshot="oz",
                    purity_snapshot=Decimal("0.9990"),
                    quantity=0,
                    unit_price_snapshot=Decimal("10.00"),
                    line_total_snapshot=Decimal("0.00"),
                )
