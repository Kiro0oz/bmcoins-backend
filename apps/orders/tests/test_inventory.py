"""Integration tests for atomic post-confirmation stock deduction & cancel rollback."""
from decimal import Decimal

from django.test import TestCase

from apps.catalog.models import Category, Product, ProductStatusChoices
from apps.orders.models import Order, OrderItem, OrderStatusChoices
from apps.orders.services.inventory import InsufficientStockError, transition_order_status


class OrderInventoryStateMachineTests(TestCase):
    def setUp(self):
        self.cat = Category.objects.create(name="Silver Coins")
        self.coin = Product.objects.create(
            category=self.cat,
            name="1 oz Silver Eagle",
            weight=Decimal("1.0000"),
            stock=10,
            status=ProductStatusChoices.IN_STOCK,
        )
        self.pre_bar = Product.objects.create(
            category=self.cat,
            name="Pre-Order 10 oz Bar",
            weight=Decimal("10.0000"),
            stock=0,
            status=ProductStatusChoices.PRE_ORDER,
        )

    def _create_order(self, order_number: str, items: list[tuple[Product, int]]) -> Order:
        order = Order.objects.create(
            order_number=order_number,
            first_name="Alice",
            last_name="Buyer",
            phone="+15551112222",
            email="alice@example.com",
            spot_price_snapshot=Decimal("32.0000"),
            subtotal_snapshot=Decimal("100.00"),
            total_snapshot=Decimal("100.00"),
            status=OrderStatusChoices.NEW,
            stock_deducted=False,
        )
        for prod, qty in items:
            OrderItem.objects.create(
                order=order,
                product=prod,
                product_name_snapshot=prod.name,
                weight_snapshot=prod.weight,
                weight_unit_snapshot="oz",
                purity_snapshot=Decimal("0.9990"),
                quantity=qty,
                unit_price_snapshot=Decimal("38.00"),
                line_total_snapshot=Decimal("38.00") * qty,
            )
        return order

    def test_contacted_does_not_deduct_confirm_deducts_once_and_cancel_restores(self):
        order = self._create_order("BM-10001", [(self.coin, 10)])

        transition_order_status(order, OrderStatusChoices.CONTACTED)
        self.coin.refresh_from_db()
        self.assertEqual(self.coin.stock, 10)
        self.assertFalse(order.stock_deducted)

        # Confirming consumes all 10 -> auto-flips product to out_of_stock
        transition_order_status(order, OrderStatusChoices.CONFIRMED, note="Wire agreed")
        self.coin.refresh_from_db()
        self.assertEqual(self.coin.stock, 0)
        self.assertEqual(self.coin.status, ProductStatusChoices.OUT_OF_STOCK)
        self.assertTrue(order.stock_deducted)
        self.assertIsNotNone(order.stock_deducted_at)

        # Transitioning confirmed -> paid MUST NOT double-deduct
        transition_order_status(order, OrderStatusChoices.PAID)
        self.coin.refresh_from_db()
        self.assertEqual(self.coin.stock, 0)

        # Cancelling restores 10 and re-enables in_stock
        transition_order_status(order, OrderStatusChoices.CANCELLED, note="Customer cancelled")
        self.coin.refresh_from_db()
        self.assertEqual(self.coin.stock, 10)
        self.assertEqual(self.coin.status, ProductStatusChoices.IN_STOCK)
        self.assertFalse(order.stock_deducted)
        self.assertEqual(order.status_logs.count(), 4)

    def test_insufficient_stock_strictly_blocks_confirm(self):
        order = self._create_order("BM-10002", [(self.coin, 15)])

        with self.assertRaises(InsufficientStockError) as ctx:
            transition_order_status(order, OrderStatusChoices.CONFIRMED)
        self.assertIn("requested 15, available 10", str(ctx.exception))

        order.refresh_from_db()
        self.coin.refresh_from_db()
        self.assertEqual(order.status, OrderStatusChoices.NEW)
        self.assertFalse(order.stock_deducted)
        self.assertEqual(self.coin.stock, 10)
        self.assertEqual(order.status_logs.count(), 0)

    def test_pre_order_item_with_zero_stock_confirms_cleanly(self):
        order = self._create_order("BM-10003", [(self.pre_bar, 5)])
        transition_order_status(order, OrderStatusChoices.CONFIRMED)
        self.pre_bar.refresh_from_db()
        self.assertEqual(self.pre_bar.stock, 0)
        self.assertEqual(self.pre_bar.status, ProductStatusChoices.PRE_ORDER)
        self.assertTrue(order.stock_deducted)
