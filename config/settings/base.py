"""Base Django settings shared across all BMcoins environments."""
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    DJANGO_ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CSRF_TRUSTED_ORIGINS=(list, []),
    CORS_ALLOWED_ORIGINS=(list, []),
    ADMIN_URL_PATH=(str, "admin/"),
    DATABASE_URL=(str, f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
    MEDIA_ROOT=(str, str(BASE_DIR / "media")),
    STOREFRONT_URL=(str, "http://localhost:3000"),
    INTERNAL_SYNC_SECRET=(str, ""),
    RESEND_ENABLED=(bool, False),
    RESEND_API_KEY=(str, ""),
    RESEND_FROM_EMAIL=(str, "BMcoins Orders <orders@bmcoins.com>"),
    ORDER_NOTIFICATION_EMAILS=(list, []),
)

# Load .env file if present (Railway injects env vars directly in production)
env_file = BASE_DIR / ".env"
if env_file.exists():
    environ.Env.read_env(env_file)

SECRET_KEY = env("DJANGO_SECRET_KEY", default="")
DEBUG = env("DJANGO_DEBUG")
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = [origin.rstrip("/") for origin in env("CSRF_TRUSTED_ORIGINS") if origin.strip()]
ADMIN_URL_PATH = env("ADMIN_URL_PATH")

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
DJANGO_APPS = [
    "jazzmin",  # Must precede django.contrib.admin
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "drf_spectacular",
    "django_filters",
    "corsheaders",
    "import_export",
    "simple_history",
    "axes",
]

LOCAL_APPS = [
    "apps.core",
    "apps.pricing",
    "apps.catalog",
    "apps.orders",
    "apps.dashboard",
]

# django-cleanup must be placed last in INSTALLED_APPS
CLEANUP_APPS = [
    "django_cleanup.apps.CleanupConfig",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS + CLEANUP_APPS

# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "simple_history.middleware.HistoryRequestMiddleware",
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
DATABASES = {
    "default": env.db("DATABASE_URL"),
}

# ---------------------------------------------------------------------------
# Authentication & Axes
# ---------------------------------------------------------------------------
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

AXES_ENABLED = True
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 0.5  # 30 minutes
AXES_RESET_ON_SUCCESS = True
AXES_HTTP_RESPONSE_CODE = 403  # django-axes 9.x defaults to 429; keep 403 per spec

# ---------------------------------------------------------------------------
# Internationalization (US English, UTC storage)
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static & Media Files
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"] if (BASE_DIR / "static").exists() else []

MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# CORS (Strict explicit origins — never allow-all)
# ---------------------------------------------------------------------------
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGINS = [origin.rstrip("/") for origin in env("CORS_ALLOWED_ORIGINS") if origin.strip()]

# ---------------------------------------------------------------------------
# Django REST Framework (camelCase wire format + OpenAPI + Throttling)
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": (
        "djangorestframework_camel_case.render.CamelCaseJSONRenderer",
    ),
    "DEFAULT_PARSER_CLASSES": (
        "djangorestframework_camel_case.parser.CamelCaseJSONParser",
        "rest_framework.parsers.FormParser",
        "rest_framework.parsers.MultiPartParser",
    ),
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.core.exceptions.bmcoins_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "anon": "120/min",
        "public": "120/min",
        "reviews": "60/min",
        "spot_live": "180/min",
        "quote": "30/min",
        "orders": "10/min",
    },
    "JSON_UNDERSCOREIZE": {
        "no_underscore_before_number": True,
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "BMcoins Bullion API",
    "DESCRIPTION": "REST API for the BMcoins real-time US silver bullion storefront.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "CAMELIZE_NAMES": True,
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.contrib.djangorestframework_camel_case.camelize_serializer_fields",
    ],
}

# ---------------------------------------------------------------------------
# Django Jazzmin Admin Branding, Navigation & UI Tweaks
# ---------------------------------------------------------------------------
STOREFRONT_URL = env("STOREFRONT_URL")
_ADMIN_PATH_CLEAN = ADMIN_URL_PATH.strip("/") + "/"

JAZZMIN_SETTINGS = {
    "site_title": "BMcoins Admin",
    "site_header": "BMcoins",
    "site_brand": "BMcoins",
    "site_logo": "admin/img/bmcoins-mark.svg",
    "login_logo": "admin/img/bmcoins-mark.svg",
    "site_icon": "admin/img/bmcoins-mark.svg",
    "site_logo_classes": "img-circle elevation-2",
    "welcome_sign": "Welcome to BMcoins Bullion Desk",
    "copyright": "BMcoins LLC",
    "search_model": ["orders.Order", "catalog.Product"],
    "topmenu_links": [
        {"name": "Dashboard", "url": "admin:index"},
        {"name": "View Storefront", "url": STOREFRONT_URL, "new_window": True},
        {
            "name": "Force Spot Sync",
            "url": f"/{_ADMIN_PATH_CLEAN}#bm-spot-banner",
            "permissions": ["pricing.change_pricingconfig"],
        },
    ],
    "show_sidebar": True,
    "navigation_expanded": True,
    "order_with_respect_to": [
        "orders",
        "orders.Order",
        "orders.CustomerLead",
        "orders.PriceLock",
        "catalog",
        "catalog.Category",
        "catalog.Product",
        "pricing",
        "pricing.PricingConfig",
        "pricing.SpotPrice",
        "pricing.SpotPriceHistory",
        "core",
        "core.StoreSettings",
        "core.CustomerReview",
        "auth",
    ],
    "icons": {
        "auth": "fas fa-users-cog",
        "auth.user": "fas fa-user",
        "auth.Group": "fas fa-user-shield",
        "orders": "fas fa-shopping-bag",
        "orders.Order": "fas fa-receipt",
        "orders.CustomerLead": "fas fa-address-book",
        "orders.PriceLock": "fas fa-lock",
        "orders.OrderItem": "fas fa-list",
        "orders.OrderStatusLog": "fas fa-history",
        "catalog": "fas fa-coins",
        "catalog.Category": "fas fa-sitemap",
        "catalog.Product": "fas fa-gem",
        "catalog.PriceTier": "fas fa-layer-group",
        "catalog.ProductImage": "fas fa-images",
        "catalog.ProductHighlight": "fas fa-star",
        "pricing": "fas fa-chart-line",
        "pricing.PricingConfig": "fas fa-sliders-h",
        "pricing.SpotPrice": "fas fa-broadcast-tower",
        "pricing.SpotPriceHistory": "fas fa-chart-area",
        "core": "fas fa-cog",
        "core.StoreSettings": "fas fa-store",
        "core.CustomerReview": "fas fa-comment-dots",
    },
    "default_icon_parents": "fas fa-folder",
    "default_icon_children": "fas fa-circle",
    "related_modal_active": True,
    "custom_css": "admin/css/bmcoins_jazzmin.css",
    "show_ui_builder": False,
    "changeform_format": "horizontal_tabs",
    "changeform_format_overrides": {
        "auth.user": "collapsible",
        "auth.group": "vertical_tabs",
    },
}

JAZZMIN_UI_TWEAKS = {
    "navbar_small_text": False,
    "footer_small_text": False,
    "body_small_text": False,
    "brand_small_text": False,
    "brand_colour": False,
    "accent": "accent-dark",
    "navbar": "navbar-white navbar-light",
    "no_navbar_border": False,
    "navbar_fixed": True,
    "layout_boxed": False,
    "footer_fixed": False,
    "sidebar_fixed": True,
    "sidebar": "sidebar-dark-primary",
    "sidebar_nav_small_text": False,
    "sidebar_disable_expand": False,
    "sidebar_nav_child_indent": True,
    "sidebar_nav_compact_style": False,
    "sidebar_nav_legacy_style": False,
    "sidebar_nav_flat_style": False,
    "theme": "default",
    "dark_mode_theme": None,
    "default_theme_mode": "light",
    "button_classes": {
        "primary": "btn-dark",
        "secondary": "btn-outline-secondary",
        "info": "btn-outline-dark",
        "warning": "btn-outline-warning",
        "danger": "btn-outline-danger",
        "success": "btn-success",
    },
}

# ---------------------------------------------------------------------------
# Integrations & Notifications
# ---------------------------------------------------------------------------
INTERNAL_SYNC_SECRET = env("INTERNAL_SYNC_SECRET")
RESEND_ENABLED = env("RESEND_ENABLED")
RESEND_API_KEY = env("RESEND_API_KEY")
RESEND_FROM_EMAIL = env("RESEND_FROM_EMAIL")
ORDER_NOTIFICATION_EMAILS = env("ORDER_NOTIFICATION_EMAILS")
