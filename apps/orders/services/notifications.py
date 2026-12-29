"""Transactional outbox dispatcher for BMcoins order emails via Resend."""
import html
import logging

import resend
from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from apps.core.models import StoreSettings
from apps.orders.models import EmailStatusChoices, Order
from apps.orders.services.whatsapp import build_whatsapp_url, format_usd

logger = logging.getLogger(__name__)
MAX_EMAIL_ATTEMPTS = 3


def _get_sales_recipients(store_settings: StoreSettings) -> list[str]:
    configured = store_settings.get_notification_email_list()
    if configured:
        return configured
    return [
        e.strip()
        for e in (getattr(settings, "ORDER_NOTIFICATION_EMAILS", None) or [])
        if e.strip()
    ]


def _render_items_html(items) -> str:
    rows = []
    for item in items:
        name = html.escape(item.product_name_snapshot)
        rows.append(
            "<tr>"
            f"<td style='padding:8px;border-bottom:1px solid #e6e4df;'>{item.quantity} × {name}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e6e4df;text-align:right;'>{format_usd(item.unit_price_snapshot)}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e6e4df;text-align:right;font-weight:bold;'>{format_usd(item.line_total_snapshot)}</td>"
            "</tr>"
        )
    return "".join(rows)


def render_sales_alert_email(order: Order, items, store_settings: StoreSettings) -> tuple[str, str, str]:
    """Render Sales Desk Alert email (subject, html, text)."""
    subject = f"New BMcoins Order #{order.order_number} ({format_usd(order.total_snapshot)})"
    customer_wa = build_whatsapp_url(
        order.phone,
        f"Hi {order.first_name}, thank you for your BMcoins order #{order.order_number}.",
    )
    items_text = "\n".join(
        f"- {i.quantity} x {i.product_name_snapshot} @ {format_usd(i.unit_price_snapshot)} = {format_usd(i.line_total_snapshot)}"
        for i in items
    )
    loc = ", ".join(p for p in (order.city, order.state) if p) or "Not provided"
    text_body = (
        f"New Order #{order.order_number}\n"
        f"Customer: {order.customer_full_name}\n"
        f"Phone: {order.phone}\n"
        f"Email: {order.email}\n"
        f"Location: {loc}\n"
        f"Preferred Contact: {order.get_preferred_contact_display()}\n\n"
        f"Items:\n{items_text}\n\n"
        f"Spot at Order: {format_usd(order.spot_price_snapshot)}/oz\n"
        f"Estimated Total: {format_usd(order.total_snapshot)}\n"
        f"Notes: {order.customer_notes or 'None'}\n\n"
        f"WhatsApp Customer: {customer_wa}\n"
    )
    html_body = (
        "<div style='font-family:Arial,sans-serif;max-width:600px;color:#111111;'>"
        f"<h2 style='margin-bottom:4px;'>New Order #{html.escape(order.order_number)}</h2>"
        f"<p style='color:#666;margin-top:0;'>Estimated Total: <strong>{format_usd(order.total_snapshot)}</strong> · "
        f"Spot: {format_usd(order.spot_price_snapshot)}/oz</p>"
        f"<p><strong>Customer:</strong> {html.escape(order.customer_full_name)}<br>"
        f"<strong>Phone:</strong> {html.escape(order.phone)}<br>"
        f"<strong>Email:</strong> {html.escape(order.email)}<br>"
        f"<strong>Location:</strong> {html.escape(loc)}<br>"
        f"<strong>Preferred Contact:</strong> {html.escape(order.get_preferred_contact_display())}</p>"
        "<table style='width:100%;border-collapse:collapse;margin:16px 0;'>"
        "<thead><tr>"
        "<th style='text-align:left;padding:8px;border-bottom:2px solid #111;'>Item</th>"
        "<th style='text-align:right;padding:8px;border-bottom:2px solid #111;'>Unit</th>"
        "<th style='text-align:right;padding:8px;border-bottom:2px solid #111;'>Total</th>"
        "</tr></thead>"
        f"<tbody>{_render_items_html(items)}</tbody></table>"
        f"<p><strong>Notes:</strong> {html.escape(order.customer_notes or 'None')}</p>"
        f"<p><a href='{html.escape(customer_wa)}' "
        "style='display:inline-block;background:#111;color:#fff;padding:10px 18px;text-decoration:none;'>"
        "WhatsApp Customer</a></p>"
        "</div>"
    )
    return subject, html_body, text_body


def render_customer_confirmation_email(
    order: Order, items, store_settings: StoreSettings
) -> tuple[str, str, str]:
    """Render Customer Confirmation email (strictly omits any private commission/melt info)."""
    subject = f"Your {store_settings.brand_name} Order Request #{order.order_number}"
    items_text = "\n".join(
        f"- {i.quantity} x {i.product_name_snapshot} @ {format_usd(i.unit_price_snapshot)} = {format_usd(i.line_total_snapshot)}"
        for i in items
    )
    text_body = (
        f"Hi {order.first_name},\n\n"
        f"Thank you for your order request #{order.order_number} with {store_settings.brand_name}.\n"
        "A member of our US sales team will contact you shortly to confirm your order and payment method.\n\n"
        f"Items:\n{items_text}\n\n"
        f"Silver Spot at Order: {format_usd(order.spot_price_snapshot)}/oz\n"
        f"Estimated Total: {format_usd(order.total_snapshot)}\n\n"
        f"{store_settings.checkout_disclaimer}\n"
    )
    html_body = (
        "<div style='font-family:Arial,sans-serif;max-width:600px;color:#111111;'>"
        f"<h2 style='margin-bottom:4px;'>Order Request #{html.escape(order.order_number)} Received</h2>"
        f"<p>Hi {html.escape(order.first_name)}, thank you for choosing {html.escape(store_settings.brand_name)}. "
        "A member of our US sales team will contact you shortly to confirm your order and payment method.</p>"
        "<table style='width:100%;border-collapse:collapse;margin:16px 0;'>"
        "<thead><tr>"
        "<th style='text-align:left;padding:8px;border-bottom:2px solid #111;'>Item</th>"
        "<th style='text-align:right;padding:8px;border-bottom:2px solid #111;'>Unit</th>"
        "<th style='text-align:right;padding:8px;border-bottom:2px solid #111;'>Total</th>"
        "</tr></thead>"
        f"<tbody>{_render_items_html(items)}</tbody></table>"
        f"<p><strong>Silver Spot at Order:</strong> {format_usd(order.spot_price_snapshot)}/oz<br>"
        f"<strong>Estimated Total:</strong> {format_usd(order.total_snapshot)}</p>"
        f"<p style='font-size:12px;color:#555;'>{html.escape(store_settings.checkout_disclaimer)}</p>"
        "</div>"
    )
    return subject, html_body, text_body


def _send_via_resend(*, from_email: str, to_emails: list[str], subject: str, html_body: str, text_body: str) -> None:
    resend.Emails.send(
        {
            "from": from_email,
            "to": to_emails,
            "subject": subject,
            "html": html_body,
            "text": text_body,
        }
    )


def dispatch_order_email(order: Order, store_settings: StoreSettings | None = None) -> str:
    """Send Sales Alert + optional Customer Confirmation for a single Order."""
    store_settings = store_settings or StoreSettings.get_solo()
    items = list(order.items.all())
    resend_enabled = bool(getattr(settings, "RESEND_ENABLED", False))
    api_key = (getattr(settings, "RESEND_API_KEY", "") or "").strip()
    from_email = getattr(settings, "RESEND_FROM_EMAIL", "BMcoins Orders <orders@bmcoins.com>")

    sales_recipients = _get_sales_recipients(store_settings)
    sales_email = render_sales_alert_email(order, items, store_settings)
    customer_email = (
        render_customer_confirmation_email(order, items, store_settings)
        if store_settings.send_customer_confirmation_email
        else None
    )

    if not resend_enabled or not api_key:
        logger.info(
            "[DEV EMAIL SKIP] Order #%s | sales_to=%s | subject=%s",
            order.order_number,
            sales_recipients,
            sales_email[0],
        )
        order.email_status = EmailStatusChoices.SKIPPED_DEV
        order.email_last_error = ""
        order.save(update_fields=["email_status", "email_last_error", "updated_at"])
        return EmailStatusChoices.SKIPPED_DEV

    try:
        resend.api_key = api_key
        if sales_recipients:
            _send_via_resend(
                from_email=from_email,
                to_emails=sales_recipients,
                subject=sales_email[0],
                html_body=sales_email[1],
                text_body=sales_email[2],
            )
        if customer_email is not None:
            _send_via_resend(
                from_email=from_email,
                to_emails=[order.email],
                subject=customer_email[0],
                html_body=customer_email[1],
                text_body=customer_email[2],
            )
        order.email_status = EmailStatusChoices.SENT
        order.email_sent_at = timezone.now()
        order.email_last_error = ""
        order.save(
            update_fields=["email_status", "email_sent_at", "email_last_error", "updated_at"]
        )
        return EmailStatusChoices.SENT
    except Exception as exc:
        order.email_attempts += 1
        order.email_last_error = str(exc)[:2000]
        if order.email_attempts >= MAX_EMAIL_ATTEMPTS:
            order.email_status = EmailStatusChoices.FAILED
        order.save(
            update_fields=["email_attempts", "email_last_error", "email_status", "updated_at"]
        )
        logger.warning(
            "Resend delivery failed for Order #%s (attempt %d/%d): %s",
            order.order_number,
            order.email_attempts,
            MAX_EMAIL_ATTEMPTS,
            exc,
        )
        return order.email_status


def flush_pending_order_emails(batch_size: int = 20) -> dict[str, int]:
    """Poll pending outbox rows safely (SKIP LOCKED on PostgreSQL) and send via Resend."""
    stats = {"sent": 0, "failed": 0, "pending": 0, "skipped_dev": 0}
    store_settings = StoreSettings.get_solo()

    with transaction.atomic():
        qs = Order.objects.filter(
            email_status=EmailStatusChoices.PENDING,
            email_attempts__lt=MAX_EMAIL_ATTEMPTS,
        ).order_by("created_at")

        if connection.vendor == "postgresql":
            qs = qs.select_for_update(skip_locked=True)
        else:
            qs = qs.select_for_update()

        orders = list(qs.prefetch_related("items")[:batch_size])
        for order in orders:
            result = dispatch_order_email(order, store_settings=store_settings)
            stats[result] = stats.get(result, 0) + 1

    return stats


def requeue_order_email(order: Order) -> None:
    """Reset order outbox state so the worker (or Admin) retries email delivery."""
    order.email_status = EmailStatusChoices.PENDING
    order.email_attempts = 0
    order.email_last_error = ""
    order.save(update_fields=["email_status", "email_attempts", "email_last_error", "updated_at"])
