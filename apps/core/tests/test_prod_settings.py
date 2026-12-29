"""Tests verifying production settings hardening, fail-fast checks, and Railway manifests."""
import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

BACKEND_DIR = Path(__file__).resolve().parents[3]


class ProductionSettingsTests(SimpleTestCase):
    def _run_python_with_env(self, code: str, env_overrides: dict[str, str]):
        env = os.environ.copy()
        env.pop("DJANGO_SECRET_KEY", None)
        env.pop("DATABASE_URL", None)
        env["DJANGO_SETTINGS_MODULE"] = "config.settings.prod"
        env.update(env_overrides)
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_prod_settings_fail_fast_without_secret_key(self):
        proc = self._run_python_with_env(
            "import config.settings.prod",
            {"DJANGO_SECRET_KEY": ""},
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("ImproperlyConfigured", proc.stderr)
        self.assertIn("DJANGO_SECRET_KEY", proc.stderr)

    def test_prod_settings_hardening_and_railway_postgres_url(self):
        code = (
            "from config.settings import prod; "
            "assert prod.DEBUG is False; "
            "assert prod.SECURE_SSL_REDIRECT is True; "
            "assert prod.SESSION_COOKIE_SECURE is True; "
            "assert prod.CSRF_COOKIE_SECURE is True; "
            "assert prod.SECURE_HSTS_SECONDS == 31536000; "
            "assert prod.SECURE_PROXY_SSL_HEADER == ('HTTP_X_FORWARDED_PROTO', 'https'); "
            "assert r'^api/v1/health/$' in prod.SECURE_REDIRECT_EXEMPT; "
            "assert prod.DATABASES['default']['ENGINE'] == 'django.db.backends.postgresql'; "
            "assert prod.DATABASES['default']['CONN_MAX_AGE'] == 60; "
            "assert prod.DATABASES['default']['CONN_HEALTH_CHECKS'] is True; "
            "assert prod.STORAGES['staticfiles']['BACKEND'] == "
            "'whitenoise.storage.CompressedManifestStaticFilesStorage'; "
            "assert prod.MEDIA_ROOT.as_posix().endswith('/app/media'); "
            "print('PROD_OK')"
        )
        proc = self._run_python_with_env(
            code,
            {
                "DJANGO_SECRET_KEY": "x" * 64,
                "DATABASE_URL": "postgres://bmuser:bmpass@postgres.railway.internal:5432/railway",
                "MEDIA_ROOT": "/app/media",
                "DJANGO_ALLOWED_HOSTS": "api.bmcoins.com,.up.railway.app",
                "CSRF_TRUSTED_ORIGINS": "https://api.bmcoins.com,https://*.up.railway.app",
            },
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("PROD_OK", proc.stdout)

    def test_railway_manifests_and_runbook_exist(self):
        procfile = (BACKEND_DIR / "Procfile").read_text(encoding="utf-8")
        self.assertIn("gunicorn config.wsgi:application", procfile)
        self.assertIn("run_spot_worker", procfile)
        self.assertIn("prune_spot_history", procfile)
        self.assertIn("collectstatic --noinput", procfile)

        railway_toml = (BACKEND_DIR / "railway.toml").read_text(encoding="utf-8")
        self.assertIn('healthcheckPath = "/api/v1/health/"', railway_toml)
        self.assertIn("preDeployCommand", railway_toml)

        runtime_txt = (BACKEND_DIR / "runtime.txt").read_text(encoding="utf-8")
        self.assertIn("python-3.12", runtime_txt)

        readme = (BACKEND_DIR / "README.md").read_text(encoding="utf-8")
        for needle in (
            "bmcoins-api",
            "bmcoins-worker",
            "bmcoins-cron",
            "/app/media",
            "0 2 * * *",
            "RESEND_API_KEY",
            "setup_roles",
            "backfill_spot_history",
        ):
            self.assertIn(needle, readme)
