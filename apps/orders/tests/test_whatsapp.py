"""Unit tests for WhatsApp message formatting and wa.me URL encoding."""
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import unquote

from django.test import SimpleTestCase

from apps.orders.services.whatsapp import build_order_whatsapp_message, build_whatsapp_url


class WhatsAppBuilderTests(SimpleTestCase):
    def test_message_template_and_pre_order_label(self):
        order = SimpleNamespace(
            order_number="BM-10042",
            first_name="John",
            last_name="Smith",
            phone="+15559876543",
            state="TX",
            city="Austin",
            spot_price_snapshot=Decimal("32.0000"),
            total_snapshot=Decimal("1081.08"),
            customer_notes="Prefer bank wire.",
            get_preferred_contact_display=lambda: "WhatsApp",
        )
        items = [
            SimpleNamespace(
                product_id="p1",
                product_name_snapshot="1 oz American Silver Eagle",
                quantity=20,
                unit_price_snapshot=Decimal("37.47"),
                line_total_snapshot=Decimal("749.40"),
            ),
            SimpleNamespace(
                product_id="p2",
                product_name_snapshot="10 oz Silver Bar",
                quantity=1,
                unit_price_snapshot=Decimal("331.68"),
                line_total_snapshot=Decimal("331.68"),
            ),
        ]
        msg = build_order_whatsapp_message(order, items, pre_order_product_ids={"p2"})
        self.assertIn("New BMcoins Order #BM-10042", msg)
        self.assertIn("Name: John Smith", msg)
        self.assertIn("Location: Austin, TX", msg)
        self.assertIn("- 20 x 1 oz American Silver Eagle @ $37.47 = $749.40", msg)
        self.assertIn("- 1 x 10 oz Silver Bar [Pre-Order] @ $331.68 = $331.68", msg)
        self.assertIn("Silver Spot at Order: $32.00/oz", msg)
        self.assertIn("Estimated Total: $1,081.08", msg)
        self.assertIn("Preferred Contact: WhatsApp", msg)
        self.assertIn("Notes: Prefer bank wire.", msg)

        url = build_whatsapp_url("+1 (555) 123-4567", msg)
        self.assertTrue(url.startswith("https://wa.me/15551234567?text="))
        self.assertIn("BM-10042", unquote(url))
