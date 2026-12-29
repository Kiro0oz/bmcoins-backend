"""Unit and integration tests for TASK-001 scaffold, health check, error envelope, and admin."""
from unittest.mock import patch

from django.db import DatabaseError
from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.exceptions import BMcoinsAPIException


class HealthAndScaffoldTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_health_endpoint_ok(self):
        response = self.client.get("/api/v1/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "database": "connected"})
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_health_endpoint_db_failure_returns_503(self):
        with patch("apps.core.views.connection.cursor", side_effect=DatabaseError("down")):
            response = self.client.get("/api/v1/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "error", "database": "unreachable"})

    def test_error_envelope_on_404(self):
        response = self.client.get("/api/v1/non-existent-endpoint/")
        self.assertEqual(response.status_code, 404)

    def test_bmcoins_api_exception_envelope(self):
        from apps.core.exceptions import bmcoins_exception_handler

        exc = BMcoinsAPIException(
            detail="Your lock expired.",
            code="PRICE_LOCK_EXPIRED",
            status_code=400,
            details={"token": "abc"},
        )
        response = bmcoins_exception_handler(exc, {})
        self.assertIsNotNone(response)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.data,
            {
                "error": {
                    "code": "PRICE_LOCK_EXPIRED",
                    "message": "Your lock expired.",
                    "details": {"token": "abc"},
                }
            },
        )

    def test_openapi_schema_and_swagger_docs(self):
        schema_resp = self.client.get("/api/schema/")
        self.assertEqual(schema_resp.status_code, 200)
        docs_resp = self.client.get("/api/docs/")
        self.assertEqual(docs_resp.status_code, 200)

    def test_jazzmin_admin_login_screen(self):
        resp = self.client.get("/admin/login/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "BMcoins")
        self.assertContains(resp, "jazzmin")
