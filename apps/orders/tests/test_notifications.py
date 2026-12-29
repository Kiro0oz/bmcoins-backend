"""Unit and integration tests for Resend transactional email outbox dispatcher."""
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings

from apps.core.models import StoreSettings
from apps.orders.models import EmailStatusChoices, Order, OrderItem
from apps.orders.services.notifications import (
    flush_pending_order_emails,
    requeue_order_email,
)


class OrderNotificationsTests(TestCase):
    def setUp(self):
        self.store = StoreSettings.get_solo()
        self.store.order_notification_emails = "sales@bmcoins.com, desk@bmcoins.com"
        self.store.send_customer_confirmation_email = True
        self.store.save()

        self.order = Order.objects.create(
            order_number="BM-10001",
            first_name="John",
            last_name="Smith",
            phone="+15559876543",
            email="john@example.com",
            spot_price_snapshot=Decimal("32.0000"),
            subtotal_snapshot=Decimal("74.94"),
            total_snapshot=Decimal("74.94"),
            customer_notes="<script>bad</script>Call me",
            email_status=EmailStatusChoices.PENDING,
        )
        OrderItem.objects.create(
            order=self.order,
            product_name_snapshot="1 oz American Silver Eagle",
            weight_snapshot=Decimal("1.0000"),
            weight_unit_snapshot="oz",
            purity_snapshot=Decimal("0.9990"),
            quantity=2,
            melt_value_snapshot=Decimal("31.97"),
            commission_applied_snapshot=Decimal("5.50"),
            unit_price_snapshot=Decimal("37.47"),
            line_total_snapshot=Decimal("74.94"),
        )

    @override_settings(RESEND_ENABLED=False, RESEND_API_KEY="")
    def test_dev_mode_marks_skipped_dev_without_calling_resend(self):
        with patch("apps.orders.services.notifications.resend.Emails.send") as mock_send:
            stats = flush_pending_order_emails()
            mock_send.assert_not_called()

        self.assertEqual(stats["skipped_dev"], 1)
        self.order.refresh_from_db()
        self.assertEqual(self.order.email_status, EmailStatusChoices.SKIPPED_DEV)

    @override_settings(
        RESEND_ENABLED=True,
        RESEND_API_KEY="re_test_key",
        RESEND_FROM_EMAIL="BMcoins <orders@bmcoins.com>",
    )
    def test_sends_sales_and_customer_emails_without_leaking_commission(self):
        sent_payloads = []

        def fake_send(payload):
            sent_payloads.append(payload)
            return {"id": "email_123"}

        with patch("apps.orders.services.notifications.resend.Emails.send", side_effect=fake_send):
            stats = flush_pending_order_emails()

        self.assertEqual(stats["sent"], 1)
        self.assertEqual(len(sent_payloads), 2)

        sales_payload, customer_payload = sent_payloads
        self.assertEqual(sales_payload["to"], ["sales@bmcoins.com", "desk@bmcoins.com"])
        self.assertEqual(customer_payload["to"], ["john@example.com"])
        # XSS escaped in sales email; internal WhatsApp outreach link retained for staff
        self.assertNotIn("<script>", sales_payload["html"])
        self.assertIn("WhatsApp Customer", sales_payload["html"])
        # Customer email shows team follow-up confirmation and omits WhatsApp CTA
        self.assertIn("confirm your order and payment method", customer_payload["html"])
        self.assertIn("confirm your order and payment method", customer_payload["text"])
        self.assertNotIn("Continue on WhatsApp", customer_payload["html"])
        self.assertNotIn("Continue on WhatsApp", customer_payload["text"])
        self.assertNotIn("wa.me", customer_payload["html"])
        self.assertNotIn("wa.me", customer_payload["text"])
        # Commission & melt strictly excluded from customer email
        self.assertNotIn("31.97", customer_payload["html"])
        self.assertNotIn("5.50", customer_payload["html"])
        self.assertNotIn("commission", customer_payload["html"].lower())

        self.order.refresh_from_db()
        self.assertEqual(self.order.email_status, EmailStatusChoices.SENT)
        self.assertIsNotNone(self.order.email_sent_at)

    @override_settings(RESEND_ENABLED=True, RESEND_API_KEY="re_test_key")
    def test_retries_and_marks_failed_after_3_attempts_and_requeues(self):
        with patch(
            "apps.orders.services.notifications.resend.Emails.send",
            side_effect=RuntimeError("Resend 502"),
        ):
            flush_pending_order_emails()
            self.order.refresh_from_db()
            self.assertEqual(self.order.email_status, EmailStatusChoices.PENDING)
            self.assertEqual(self.order.email_attempts, 1)

            flush_pending_order_emails()
            self.order.refresh_from_db()
            self.assertEqual(self.order.email_status, EmailStatusChoices.PENDING)
            self.assertEqual(self.order.email_attempts, 2)

            flush_pending_order_emails()
            self.order.refresh_from_db()
            self.assertEqual(self.order.email_status, EmailStatusChoices.FAILED)
            self.assertEqual(self.order.email_attempts, 3)
            self.assertIn("Resend 502", self.order.email_last_error)

        # Manual Admin retry resets outbox
        requeue_order_email(self.order)
        self.order.refresh_from_db()
        self.assertEqual(self.order.email_status, EmailStatusChoices.PENDING)
        self.assertEqual(self.order.email_attempts, 0)
