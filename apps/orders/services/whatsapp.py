"""WhatsApp message formatting and wa.me deep-link builder."""
import re
from urllib.parse import quote


def _digits_only(phone: str) -> str:
    return re.sub(r"\D", "", phone or "")


def format_usd(amount) -> str:
    return f"${amount:,.2f}"


def build_order_whatsapp_message(
    order,
    items,
    pre_order_product_ids: set[str] | None = None,
) -> str:
    """Build the standardized BMcoins order summary matching PRD 04 Section 6."""
    pre_ids = pre_order_product_ids or set()
    lines = [
        f"New BMcoins Order #{order.order_number}",
        f"Name: {order.first_name} {order.last_name}",
        f"Phone: {order.phone}",
    ]
    if order.state:
        location = f"{order.city}, {order.state}" if order.city else order.state
        lines.append(f"Location: {location}")

    lines.append("")
    lines.append("Items:")
    for item in items:
        pid = str(item.product_id) if item.product_id else ""
        suffix = " [Pre-Order]" if pid in pre_ids else ""
        lines.append(
            f"- {item.quantity} x {item.product_name_snapshot}{suffix} "
            f"@ {format_usd(item.unit_price_snapshot)} = {format_usd(item.line_total_snapshot)}"
        )

    lines.append("")
    lines.append(f"Silver Spot at Order: {format_usd(order.spot_price_snapshot)}/oz")
    lines.append(f"Estimated Total: {format_usd(order.total_snapshot)}")
    lines.append(f"Preferred Contact: {order.get_preferred_contact_display()}")
    if order.customer_notes:
        lines.append(f"Notes: {order.customer_notes}")
    return "\n".join(lines)


def build_whatsapp_url(store_phone: str, message: str) -> str:
    """Return properly URL-encoded https://wa.me/{digits}?text=... deep link."""
    digits = _digits_only(store_phone)
    return f"https://wa.me/{digits}?text={quote(message, safe='')}"
