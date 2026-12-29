# BMcoins Backend — Local Setup & Railway Production Runbook

Django 5.2 LTS + DRF + **Django Jazzmin** Admin Dashboard powering the **BMcoins** US silver bullion storefront (`XAG/USD` real-time OTC pricing, confidential commissions, WhatsApp `wa.me` checkout, and Resend email outbox).

---

## 1. Local Development Quick Start

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env and set DJANGO_SECRET_KEY (leave DATABASE_URL on SQLite for local dev)

.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py setup_roles
.\.venv\Scripts\python.exe manage.py seed_bmcoins
.\.venv\Scripts\python.exe manage.py fetch_spot_once
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver
```

- **Jazzmin Admin Dashboard:** `http://localhost:8000/admin/`
- **OpenAPI / Swagger UI:** `http://localhost:8000/api/docs/`
- **Health Check:** `http://localhost:8000/api/v1/health/`

### Useful Management Commands
| Command | Purpose |
|---|---|
| `manage.py fetch_spot_once` | Fetch one dual-verified OTC silver spot quote (`GoldPrice.org` + `Gold-API.com`) |
| `manage.py run_spot_worker` | Continuous worker: 60s silver spot sync + 5s Resend email outbox flush |
| `manage.py prune_spot_history` | Daily history downsampling (`1m` → `1h` → `1d`) & expired `PriceLock` cleanup |
| `manage.py backfill_spot_history` | Backfill initial historical chart points (`24H`–`5Y`) |
| `manage.py setup_roles` | Idempotently create `Store Manager` and `Sales Representative` RBAC groups |
| `manage.py seed_bmcoins` | Seed initial categories, 8 silver products, tiers, highlights & reviews |

---

## 2. Railway Production Architecture (3 Services + PostgreSQL + Volume)

Set the **Root Directory** to `/` (default / empty) on all three Railway services pointing to this standalone backend repository:

1. **Managed PostgreSQL 16 (`Postgres`)**
   - Provision from Railway **+ New → Database → Add PostgreSQL**.
   - Railway injects `DATABASE_URL` automatically into linked services.

2. **Web Service (`bmcoins-api`)**
   - Uses `railway.toml` / `Procfile`:
     - **Pre-Deploy / Release:** `python manage.py migrate --noinput`
     - **Start Command:** `sh -c 'python manage.py collectstatic --noinput && exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 3 --timeout 60'`
     - **Healthcheck Path:** `/api/v1/health/` (`healthcheck.railway.app` is auto-allowed in `prod.py`)
   - Attach a **Railway Persistent Volume** mounted at **`/app/media`** so uploaded product & category images persist across deployments.
   - Generate a public HTTPS domain (or attach custom domain `api.bmcoins.com`).

3. **Background Worker Service (`bmcoins-worker`)**
   - **Start Command:** `python manage.py run_spot_worker`
   - Runs continuously (60s live OTC silver spot ingestion + 5s Resend email outbox dispatch using PostgreSQL `SKIP LOCKED`).
   - Do **not** assign a public domain to this service.

4. **Scheduled Cron Service (`bmcoins-cron`)**
   - **Schedule:** `0 2 * * *` (Daily at `02:00 UTC`)
   - **Start Command:** `python manage.py prune_spot_history`

---

## 3. Required Production Environment Variables (Shared Across Services)

| Variable | Example / Notes |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.prod` |
| `DJANGO_SECRET_KEY` | Strong 50+ char random secret (app refuses to boot if unset) |
| `DJANGO_DEBUG` | `False` (forced `False` in `prod.py`) |
| `DJANGO_ALLOWED_HOSTS` | `api.bmcoins.com,.up.railway.app` |
| `CSRF_TRUSTED_ORIGINS` | `https://api.bmcoins.com,https://*.up.railway.app` |
| `ADMIN_URL_PATH` | `admin/` (or custom obscured path, e.g., `desk-admin/`) |
| `DATABASE_URL` | Reference `${{Postgres.DATABASE_URL}}` |
| `DB_CONN_MAX_AGE` | `60` (default) |
| `MEDIA_ROOT` | `/app/media` (matches Railway Persistent Volume mount path) |
| `SERVE_MEDIA_IN_PROD` | `True` in v1 (set `False` in v2 when switching to ImageKit/S3) |
| `STOREFRONT_URL` | `https://bmcoins.com` |
| `CORS_ALLOWED_ORIGINS` | `https://bmcoins.com,https://www.bmcoins.com` (never `*`) |
| `INTERNAL_SYNC_SECRET` | Random secret for `POST /api/v1/internal/spot/sync/` |
| `RESEND_ENABLED` | `True` |
| `RESEND_API_KEY` | `re_xxxxxxxxxxxxxxxxxxxxxxxxxxxxx` |
| `RESEND_FROM_EMAIL` | `BMcoins Orders <orders@bmcoins.com>` (verified Resend domain) |
| `ORDER_NOTIFICATION_EMAILS` | `sales@bmcoins.com` |
| `DJANGO_LOG_LEVEL` | `INFO` |

---

## 4. First-Time Production Bootstrap Checklist

After the first successful `bmcoins-api` deploy, run once in the Railway shell for `bmcoins-api`:

```bash
python manage.py setup_roles
python manage.py createsuperuser
python manage.py seed_bmcoins          # optional initial catalog
python manage.py fetch_spot_once --fail-on-error
python manage.py backfill_spot_history
```

Then log into `https://<api-domain>/admin/`, verify the Live Silver Spot banner shows **Live Connected**, update **Store Settings** (WhatsApp number, support email, Resend recipients), and test `POST /api/v1/cart/quote/` & `GET /api/v1/health/`.

---

## 5. v2 Storage Upgrade Path (Optional)

In v2, product/category uploads can move off `/app/media` to ImageKit/S3 via Django's `STORAGES["default"]` backend in `config/settings/prod.py` and setting `SERVE_MEDIA_IN_PROD=False` — zero model or API changes required.
