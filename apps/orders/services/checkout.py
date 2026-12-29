"""Atomic order creation, PriceLock consumption, CustomerLead upsert, and WhatsApp handoff."""
import re
import uuid
from decimal import Decimal

from django.db import connection, transaction
from django.utils import timezone
from django.utils.html import strip_tags
from rest_framework import status

from apps.catalog.models import Product, ProductStatusChoices
from apps.core.exceptions import BMcoinsAPIException
from apps.core.models import StoreSettings
from apps.orders.models import (
    CustomerLead,
    EmailStatusChoices,
    Order,
    OrderItem,
    OrderStatusChoices,
    OrderStatusLog,
    PriceLock,
)
from apps.orders.services.quote import (
    get_orderable_pricing_context,
    normalize_cart_items,
    price_cart_items,
)
from apps.orders.services.whatsapp import (
    build_order_whatsapp_message,
    build_whatsapp_url,
)
from apps.pricing.services.calculator import round_usd

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
    "DC",
}


def normalize_us_phone(raw_phone: str) -> str:
    """Validate and normalize US phone numbers to E.164 (+1XXXXXXXXXX)."""
    digits = re.sub(r"\D", "", raw_phone or "")
    if len(digits) == 10:
        return f"+1{digits}"
    if len(digits) == 11 and digits.startswith("1"):
        return f"+{digits}"
    if 11 <= len(digits) <= 15:
        return f"+{digits}"
    raise BMcoinsAPIException(
        detail="Enter a valid US phone number (at least 10 digits).",
        code="INVALID_PHONE",
        status_code=status.HTTP_400_BAD_REQUEST,
    )


def sanitize_plain_text(raw: str | None, max_length: int = 1000) -> str:
    cleaned = strip_tags((raw or "")).strip()
    return cleaned[:max_length]


def _generate_order_number() -> str:
    """Generate sequential human-readable order number BM-10001+."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                "CREATE SEQUENCE IF NOT EXISTS bmcoins_order_number_seq START 10001"
            )
            cursor.execute("SELECT nextval('bmcoins_order_number_seq')")
            seq_val = cursor.fetchone()[0]
        return f"BM-{seq_val}"

    # SQLite-safe fallback inside transaction.atomic()
    last_order = (
        Order.objects.filter(order_number__startswith="BM-")
        .order_by("-created_at", "-order_number")
        .values_list("order_number", flat=True)
        .first()
    )
    if not last_order:
        return "BM-10001"
    try:
        last_num = int(last_order.split("-", 1)[1])
    except (IndexError, ValueError):
        last_num = 10000
    next_num = max(10001, last_num + 1)
    while Order.objects.filter(order_number=f"BM-{next_num}").exists():
        next_num += 1
    return f"BM-{next_num}"


def _verify_products_still_orderable(
    normalized_items: list[tuple[uuid.UUID, int]],
) -> dict[uuid.UUID, Product]:
    product_ids = [pid for pid, _ in normalized_items]
    products = {
        p.id: p
        for p in Product.objects.public_active()
        .filter(id__in=product_ids)
        .select_related("category", "category__parent")
    }
    for pid, qty in normalized_items:
        product = products.get(pid)
        if product is None:
            raise BMcoinsAPIException(
                detail="One or more products are no longer available.",
                code="PRODUCT_UNAVAILABLE",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={"productId": str(pid)},
            )
        if not product.is_orderable:
            raise BMcoinsAPIException(
                detail=f"{product.short_name} is currently {product.get_status_display()} and cannot be ordered.",
                code="PRODUCT_NOT_ORDERABLE",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={
                    "productId": str(product.id),
                    "productName": product.short_name,
                    "status": product.status,
                },
            )
        if (
            product.status == ProductStatusChoices.IN_STOCK
            and product.stock > 0
            and qty > product.stock
        ):
            raise BMcoinsAPIException(
                detail=f"Only {product.stock} units of {product.short_name} are currently available.",
                code="INSUFFICIENT_STOCK",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={
                    "productId": str(product.id),
                    "productName": product.short_name,
                    "availableStock": product.stock,
                    "requestedQuantity": qty,
                },
            )
    return products


def _upsert_customer_lead(
    first_name: str,
    last_name: str,
    phone: str,
    email: str,
    state: str,
    city: str,
    order_total: Decimal,
    now,
) -> CustomerLead:
    lead = CustomerLead.objects.select_for_update().filter(email=email).first()
    if lead is None:
        return CustomerLead.objects.create(
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            email=email,
            state=state,
            city=city,
            orders_count=1,
            total_estimated_usd=order_total,
            last_order_at=now,
        )
    lead.first_name = first_name
    lead.last_name = last_name
    lead.phone = phone
    if state:
        lead.state = state
    if city:
        lead.city = city
    lead.orders_count += 1
    lead.total_estimated_usd = round_usd(lead.total_estimated_usd + order_total)
    lead.last_order_at = now
    lead.save()
    return lead


def create_order(
    *,
    customer_data: dict,
    raw_items: list[dict],
    accepted_terms: bool,
    lock_token: str | None = None,
) -> dict:
    """Persist order snapshot first, upsert CustomerLead, and return wa.me handoff URL."""
    if accepted_terms is not True:
        raise BMcoinsAPIException(
            detail="You must accept the terms before placing an order.",
            code="TERMS_NOT_ACCEPTED",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    first_name = sanitize_plain_text(customer_data.get("first_name"), 80)
    last_name = sanitize_plain_text(customer_data.get("last_name"), 80)
    phone = normalize_us_phone(customer_data.get("phone", ""))
    email = (customer_data.get("email") or "").strip().lower()
    state = (customer_data.get("state") or "").strip().upper()
    city = sanitize_plain_text(customer_data.get("city"), 100)
    preferred_contact = (customer_data.get("preferred_contact") or "whatsapp").strip().lower()
    notes = sanitize_plain_text(customer_data.get("notes"), 1000)

    if state and state not in US_STATES:
        raise BMcoinsAPIException(
            detail=f"Invalid US state code: {state!r}.",
            code="INVALID_STATE",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    normalized_items = normalize_cart_items(raw_items)
    now = timezone.now()

    with transaction.atomic():
        price_lock: PriceLock | None = None
        price_lock_applied = False

        if lock_token:
            try:
                token_uuid = uuid.UUID(str(lock_token).strip())
            except ValueError as exc:
                raise BMcoinsAPIException(
                    detail="Invalid price lock token.",
                    code="INVALID_LOCK_TOKEN",
                    status_code=status.HTTP_400_BAD_REQUEST,
                ) from exc

            price_lock = PriceLock.objects.select_for_update().filter(token=token_uuid).first()
            if price_lock is None:
                raise BMcoinsAPIException(
                    detail="Price lock token was not found.",
                    code="INVALID_LOCK_TOKEN",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            if price_lock.is_used:
                raise BMcoinsAPIException(
                    detail="This price lock has already been used.",
                    code="PRICE_LOCK_USED",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            if price_lock.expires_at < now:
                raise BMcoinsAPIException(
                    detail="Your price lock has expired. Please refresh your quote.",
                    code="PRICE_LOCK_EXPIRED",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )

            locked_map = {
                str(entry["product_id"]): int(entry["quantity"])
                for entry in (price_lock.items_snapshot or [])
            }
            submitted_map = {str(pid): qty for pid, qty in normalized_items}
            if locked_map != submitted_map:
                raise BMcoinsAPIException(
                    detail="Cart items do not match the locked quote. Please refresh your quote.",
                    code="PRICE_LOCK_MISMATCH",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )

            products_map = _verify_products_still_orderable(normalized_items)
            spot_snapshot = price_lock.spot_price_usd_oz
            markup_snapshot = price_lock.global_markup_percent
            internal_items = list(price_lock.items_snapshot)
            subtotal_snapshot = price_lock.subtotal_usd
            price_lock.is_used = True
            price_lock.save(update_fields=["is_used"])
            price_lock_applied = True
        else:
            spot, config = get_orderable_pricing_context()
            _, internal_items, subtotal_snapshot = price_cart_items(
                normalized_items=normalized_items,
                spot_usd_oz=spot.price_usd_oz,
                global_markup_percent=config.global_markup_percent,
            )
            products_map = _verify_products_still_orderable(normalized_items)
            spot_snapshot = spot.price_usd_oz
            markup_snapshot = config.global_markup_percent

        lead = _upsert_customer_lead(
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            email=email,
            state=state,
            city=city,
            order_total=subtotal_snapshot,
            now=now,
        )

        order = Order.objects.create(
            order_number=_generate_order_number(),
            lead=lead,
            price_lock=price_lock,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            email=email,
            state=state,
            city=city,
            preferred_contact=preferred_contact,
            customer_notes=notes,
            status=OrderStatusChoices.NEW,
            spot_price_snapshot=spot_snapshot,
            global_markup_snapshot=markup_snapshot,
            subtotal_snapshot=subtotal_snapshot,
            total_snapshot=subtotal_snapshot,
            stock_deducted=False,
            email_status=EmailStatusChoices.PENDING,
        )

        order_items = []
        pre_order_ids: set[str] = set()
        for snap in internal_items:
            pid = uuid.UUID(str(snap["product_id"]))
            product = products_map.get(pid)
            if snap.get("status") == ProductStatusChoices.PRE_ORDER or (
                product and product.status == ProductStatusChoices.PRE_ORDER
            ):
                pre_order_ids.add(str(pid))

            order_items.append(
                OrderItem(
                    order=order,
                    product=product,
                    product_name_snapshot=snap["product_name"],
                    product_sku_snapshot=snap.get("sku", ""),
                    weight_snapshot=Decimal(snap["weight"]),
                    weight_unit_snapshot=snap["weight_unit"],
                    purity_snapshot=Decimal(snap["purity"]),
                    quantity=int(snap["quantity"]),
                    melt_value_snapshot=Decimal(snap["melt_value"]),
                    commission_applied_snapshot=Decimal(snap["commission_applied"]),
                    unit_price_snapshot=Decimal(snap["unit_price"]),
                    line_total_snapshot=Decimal(snap["line_total"]),
                )
            )
        created_items = OrderItem.objects.bulk_create(order_items)

        whatsapp_message = build_order_whatsapp_message(
            order=order,
            items=created_items,
            pre_order_product_ids=pre_order_ids,
        )
        order.whatsapp_message_snapshot = whatsapp_message
        order.save(update_fields=["whatsapp_message_snapshot", "updated_at"])

        OrderStatusLog.objects.create(
            order=order,
            from_status="",
            to_status=OrderStatusChoices.NEW,
            note="Order request submitted via storefront checkout.",
        )

    store_settings = StoreSettings.get_solo()
    whatsapp_url = build_whatsapp_url(store_settings.whatsapp_number, whatsapp_message)

    return {
        "order_number": order.order_number,
        "status": order.status,
        "spot_price_snapshot": float(round_usd(order.spot_price_snapshot)),
        "total_snapshot": float(round_usd(order.total_snapshot)),
        "created_at": order.created_at,
        "price_lock_applied": price_lock_applied,
        "items": [
            {
                "product_id": str(item.product_id) if item.product_id else "",
                "product_name": item.product_name_snapshot,
                "quantity": item.quantity,
                "unit_price": float(round_usd(item.unit_price_snapshot)),
                "line_total": float(round_usd(item.line_total_snapshot)),
            }
            for item in created_items
        ],
        "whatsapp_message": whatsapp_message,
        "whatsapp_url": whatsapp_url,
    }
