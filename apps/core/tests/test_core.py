"""Unit and API tests for apps.core StoreSettings and CustomerReview."""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.models import CustomerReview, StoreSettings


class StoreSettingsModelTests(TestCase):
    def test_singleton_enforces_pk_1(self):
        first = StoreSettings.get_solo()
        first.brand_name = "BMcoins US"
        first.whatsapp_number = "+1 (555) 987-6543"
        first.save()

        second = StoreSettings(brand_name="Other", whatsapp_number="+1-800-555-0199")
        second.save()

        self.assertEqual(StoreSettings.objects.count(), 1)
        solo = StoreSettings.get_solo()
        self.assertEqual(solo.pk, 1)
        self.assertEqual(solo.brand_name, "Other")
        self.assertEqual(solo.whatsapp_number, "18005550199")

    def test_singleton_cannot_be_deleted(self):
        solo = StoreSettings.get_solo()
        with self.assertRaises(ValidationError):
            solo.delete()

    def test_clean_rejects_invalid_whatsapp_digits(self):
        solo = StoreSettings.get_solo()
        solo.whatsapp_number = "123"
        with self.assertRaises(ValidationError):
            solo.full_clean()

    def test_notification_email_list_parsing(self):
        solo = StoreSettings.get_solo()
        solo.order_notification_emails = " sales@bmcoins.com , desk@bmcoins.com , "
        solo.save()
        self.assertEqual(
            solo.get_notification_email_list(),
            ["sales@bmcoins.com", "desk@bmcoins.com"],
        )

    def test_db_check_constraint_rejects_non_1_id(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StoreSettings.objects.bulk_create(
                    [StoreSettings(id=2, brand_name="Illegal Row")]
                )


class CustomerReviewModelTests(TestCase):
    def test_valid_review_creation(self):
        rev = CustomerReview.objects.create(
            author="Marcus V.",
            location="Austin, TX",
            verified_product="20 x 1 oz American Silver Eagles",
            rating=5,
            title="Fastest spot lock",
            comment="Great service.",
            display_date="2 days ago",
        )
        self.assertEqual(rev.rating, 5)
        self.assertTrue(rev.is_published)

    def test_rating_bounds_validation_and_db_constraint(self):
        bad = CustomerReview(author="A", title="T", comment="C", rating=6)
        with self.assertRaises(ValidationError):
            bad.full_clean()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CustomerReview.objects.create(
                    author="A", title="T", comment="C", rating=0
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CustomerReview.objects.create(
                    author="A", title="T", comment="C", rating=6
                )


class CoreApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_store_config_endpoint_camelcase_and_privacy(self):
        solo = StoreSettings.get_solo()
        solo.whatsapp_number = "+1 (555) 123-4567"
        solo.order_notification_emails = "secret-sales@bmcoins.com"
        solo.save()

        resp = self.client.get("/api/v1/store/config/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Cache-Control"], "public, max-age=300, s-maxage=300")
        data = resp.json()

        self.assertEqual(
            set(data.keys()),
            {
                "brandName",
                "whatsappNumber",
                "supportPhone",
                "supportEmail",
                "priceLockMinutes",
                "checkoutDisclaimer",
            },
        )
        self.assertEqual(data["whatsappNumber"], "15551234567")
        self.assertEqual(data["priceLockMinutes"], 10)
        self.assertNotIn("orderNotificationEmails", data)
        self.assertNotIn("secret-sales@bmcoins.com", resp.content.decode())

    def test_reviews_endpoint_filters_published_and_orders_correctly(self):
        CustomerReview.objects.create(
            author="Second",
            title="T2",
            comment="C2",
            rating=5,
            display_date="5 days ago",
            sort_order=2,
            is_published=True,
        )
        CustomerReview.objects.create(
            author="First",
            title="T1",
            comment="C1",
            rating=5,
            sort_order=1,
            is_published=True,
        )
        CustomerReview.objects.create(
            author="Hidden",
            title="TH",
            comment="CH",
            rating=4,
            sort_order=0,
            is_published=False,
        )

        resp = self.client.get("/api/v1/reviews/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Cache-Control"], "public, max-age=300, s-maxage=300")
        data = resp.json()

        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["author"], "First")
        self.assertEqual(data[1]["author"], "Second")
        self.assertEqual(data[1]["date"], "5 days ago")
        self.assertIn("verifiedProduct", data[0])
        self.assertTrue(len(data[0]["date"]) > 0)
