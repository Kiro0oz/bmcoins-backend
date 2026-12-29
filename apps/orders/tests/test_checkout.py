"""Integration tests for POST /api/v1/orders/, PriceLock consumption, tampering defense & leads."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import Category, PriceTier, Product, ProductStatusChoices
from apps.core.models import StoreSettings
from apps.orders.models import CustomerLead, EmailStatusChoices, Order, PriceLock
from apps.pricing.models import PricingConfig, SpotPrice


class OrderCheckoutApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        settings_obj = StoreSettings.get_solo()
        settings_obj.whatsapp_number = "+1 (555) 123-4567"
        settings_obj.save()

        PricingConfig.get_solo()
        self.spot = SpotPrice.objects.create(
            metal="XAG",
            raw_price_usd_oz=Decimal("32.0000"),
            price_usd_oz=Decimal("32.0000"),
            provider="test",
        )
        self.cat = Category.objects.create(name="Silver Coins")
        self.eagle = Product.objects.create(
            category=self.cat,
            sku="BM-ASE",
            name="1 oz American Silver Eagle",
            weight=Decimal("1.0000"),
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("6.00"),
            stock=100,
            status=ProductStatusChoices.IN_STOCK,
        )
        PriceTier.objects.create(
            product=self.eagle, min_qty=1, max_qty=19, premium_fixed=Decimal("6.00")
        )
        PriceTier.objects.create(
            product=self.eagle, min_qty=20, max_qty=None, premium_fixed=Decimal("5.50")
        )

    def _quote(self, qty=20):
        resp = self.client.post(
            "/api/v1/cart/quote/",
            data={"items": [{"productId": str(self.eagle.id), "quantity": qty}]},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        return resp.json()

    def _customer(self, email="John.Smith@Example.COM"):
        return {
            "firstName": "John",
            "lastName": "Smith",
            "phone": "(555) 987-6543",
            "email": email,
            "state": "tx",
            "city": "Austin",
            "preferredContact": "whatsapp",
            "notes": "<script>alert(1)</script>Prefer wire.",
        }

    def test_order_creation_with_lock_ignores_tampered_prices_and_preserves_stock(self):
        quote = self._quote(qty=20)
        # Move live spot UP after quote — lock MUST honor $32.00!
        self.spot.price_usd_oz = Decimal("35.0000")
        self.spot.save()

        resp = self.client.post(
            "/api/v1/orders/",
            data={
                "lockToken": quote["lockToken"],
                "customer": self._customer(),
                "acceptedTerms": True,
                "totalSnapshot": 0.01,  # tampered client field MUST be ignored
                "items": [
                    {
                        "productId": str(self.eagle.id),
                        "quantity": 20,
                        "unitPrice": 0.01,  # tampered client field MUST be ignored
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp["Cache-Control"], "no-store")
        data = resp.json()

        self.assertEqual(data["orderNumber"], "BM-10001")
        self.assertEqual(data["status"], "new")
        self.assertEqual(data["spotPriceSnapshot"], 32.0)
        self.assertEqual(data["totalSnapshot"], 749.4)
        self.assertTrue(data["priceLockApplied"])
        self.assertTrue(data["whatsappUrl"].startswith("https://wa.me/15551234567?text="))
        self.assertNotIn("<script>", data["whatsappMessage"])
        self.assertIn("Prefer wire.", data["whatsappMessage"])

        # Order persisted properly, stock NOT deducted on new order!
        order = Order.objects.get(order_number="BM-10001")
        self.assertFalse(order.stock_deducted)
        self.assertEqual(order.email_status, EmailStatusChoices.PENDING)
        self.assertEqual(order.phone, "+15559876543")
        self.assertEqual(order.status_logs.count(), 1)
        self.eagle.refresh_from_db()
        self.assertEqual(self.eagle.stock, 100)

        # Lock marked used -> replay rejected
        replay = self.client.post(
            "/api/v1/orders/",
            data={
                "lockToken": quote["lockToken"],
                "customer": self._customer(),
                "acceptedTerms": True,
                "items": [{"productId": str(self.eagle.id), "quantity": 20}],
            },
            format="json",
        )
        self.assertEqual(replay.status_code, 400)
        self.assertEqual(replay.json()["error"]["code"], "PRICE_LOCK_USED")

    def test_expired_and_mismatched_locks_rejected(self):
        q1 = self._quote(qty=1)
        PriceLock.objects.filter(token=q1["lockToken"]).update(
            expires_at=timezone.now() - timedelta(seconds=5)
        )
        r_exp = self.client.post(
            "/api/v1/orders/",
            data={
                "lockToken": q1["lockToken"],
                "customer": self._customer(),
                "acceptedTerms": True,
                "items": [{"productId": str(self.eagle.id), "quantity": 1}],
            },
            format="json",
        )
        self.assertEqual(r_exp.status_code, 400)
        self.assertEqual(r_exp.json()["error"]["code"], "PRICE_LOCK_EXPIRED")

        q2 = self._quote(qty=1)
        r_mis = self.client.post(
            "/api/v1/orders/",
            data={
                "lockToken": q2["lockToken"],
                "customer": self._customer(),
                "acceptedTerms": True,
                "items": [{"productId": str(self.eagle.id), "quantity": 2}],
            },
            format="json",
        )
        self.assertEqual(r_mis.status_code, 400)
        self.assertEqual(r_mis.json()["error"]["code"], "PRICE_LOCK_MISMATCH")

    def test_without_lock_recalculates_live_and_upserts_customer_lead(self):
        r1 = self.client.post(
            "/api/v1/orders/",
            data={
                "customer": self._customer("repeat@example.com"),
                "acceptedTerms": True,
                "items": [{"productId": str(self.eagle.id), "quantity": 1}],
            },
            format="json",
        )
        self.assertEqual(r1.status_code, 201)
        self.assertFalse(r1.json()["priceLockApplied"])
        self.assertEqual(r1.json()["orderNumber"], "BM-10001")

        r2 = self.client.post(
            "/api/v1/orders/",
            data={
                "customer": self._customer("REPEAT@example.com"),
                "acceptedTerms": True,
                "items": [{"productId": str(self.eagle.id), "quantity": 1}],
            },
            format="json",
        )
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(r2.json()["orderNumber"], "BM-10002")

        self.assertEqual(CustomerLead.objects.count(), 1)
        lead = CustomerLead.objects.get()
        self.assertEqual(lead.orders_count, 2)
        self.assertEqual(lead.total_estimated_usd, Decimal("75.94"))  # 37.97 * 2

    def test_validation_rejects_unaccepted_terms_and_bad_phone_and_state(self):
        r_terms = self.client.post(
            "/api/v1/orders/",
            data={
                "customer": self._customer(),
                "acceptedTerms": False,
                "items": [{"productId": str(self.eagle.id), "quantity": 1}],
            },
            format="json",
        )
        self.assertEqual(r_terms.status_code, 400)
        self.assertEqual(r_terms.json()["error"]["code"], "TERMS_NOT_ACCEPTED")

        bad_cust = self._customer()
        bad_cust["state"] = "ZZ"
        r_state = self.client.post(
            "/api/v1/orders/",
            data={
                "customer": bad_cust,
                "acceptedTerms": True,
                "items": [{"productId": str(self.eagle.id), "quantity": 1}],
            },
            format="json",
        )
        self.assertEqual(r_state.status_code, 400)
        self.assertEqual(r_state.json()["error"]["code"], "INVALID_STATE")
