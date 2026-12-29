"""Atomic post-confirmation inventory deduction & cancellation rollback state machine."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.catalog.models import Product, ProductStatusChoices
from apps.orders.models import Order, OrderStatusChoices, OrderStatusLog

DEDUCTION_STATUSES = {
    OrderStatusChoices.CONFIRMED,
    OrderStatusChoices.PAID,
    OrderStatusChoices.SHIPPED,
    OrderStatusChoices.DELIVERED,
}


class InsufficientStockError(ValidationError):
    """Raised when confirming/paying an order whose requested quantities exceed stock."""


def _is_pre_order_item(product: Product, order: Order) -> bool:
    return product.status == ProductStatusChoices.PRE_ORDER


def transition_order_status(
    order: Order,
    new_status: str,
    *,
    changed_by=None,
    note: str = "",
) -> Order:
    """Atomically transition order status with deadlock-free stock deduction/restoration."""
    valid_statuses = {choice for choice, _ in OrderStatusChoices.choices}
    if new_status not in valid_statuses:
        raise ValidationError(f"Invalid order status: {new_status!r}.")

    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)
        old_status = locked_order.status

        if old_status == new_status:
            return locked_order

        items = list(locked_order.items.filter(product__isnull=False))
        product_ids = sorted({item.product_id for item in items}, key=str)

        # Acquire product row locks in deterministic sorted ID order to avoid deadlocks
        locked_products: dict = {}
        if product_ids:
            locked_products = {
                p.id: p
                for p in Product.objects.select_for_update()
                .filter(id__in=product_ids)
                .order_by("id")
            }

        # Aggregate requested quantities per product in case an order has duplicate item rows
        qty_by_product: dict = {}
        for item in items:
            qty_by_product[item.product_id] = qty_by_product.get(item.product_id, 0) + item.quantity

        # 1. DEDUCT on first transition into confirmed / paid / shipped / delivered
        if new_status in DEDUCTION_STATUSES and not locked_order.stock_deducted:
            shortfalls: list[str] = []
            for pid, req_qty in qty_by_product.items():
                product = locked_products.get(pid)
                if product is None or _is_pre_order_item(product, locked_order):
                    continue
                if product.stock < req_qty:
                    shortfalls.append(
                        f"{product.short_name}: requested {req_qty}, available {product.stock}"
                    )

            if shortfalls:
                raise InsufficientStockError(
                    "Cannot confirm order due to insufficient stock — " + "; ".join(shortfalls)
                )

            for pid, req_qty in qty_by_product.items():
                product = locked_products.get(pid)
                if product is None or _is_pre_order_item(product, locked_order):
                    continue
                product.stock -= req_qty
                if product.stock == 0 and product.status == ProductStatusChoices.IN_STOCK:
                    product.status = ProductStatusChoices.OUT_OF_STOCK
                product.save(update_fields=["stock", "status", "updated_at"])

            locked_order.stock_deducted = True
            locked_order.stock_deducted_at = timezone.now()

        # 2. RESTORE on cancellation after stock was previously deducted
        elif new_status == OrderStatusChoices.CANCELLED and locked_order.stock_deducted:
            for pid, req_qty in qty_by_product.items():
                product = locked_products.get(pid)
                if product is None or _is_pre_order_item(product, locked_order):
                    continue
                product.stock += req_qty
                if product.status == ProductStatusChoices.OUT_OF_STOCK and product.stock > 0:
                    product.status = ProductStatusChoices.IN_STOCK
                product.save(update_fields=["stock", "status", "updated_at"])

            locked_order.stock_deducted = False
            locked_order.stock_deducted_at = None

        locked_order.status = new_status
        locked_order.save(
            update_fields=[
                "status",
                "stock_deducted",
                "stock_deducted_at",
                "updated_at",
            ]
        )

        OrderStatusLog.objects.create(
            order=locked_order,
            from_status=old_status,
            to_status=new_status,
            changed_by=changed_by,
            note=note,
        )

        # Keep caller instance in sync
        order.status = locked_order.status
        order.stock_deducted = locked_order.stock_deducted
        order.stock_deducted_at = locked_order.stock_deducted_at
        return locked_order
