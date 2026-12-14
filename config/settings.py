"""
Django settings for config project.
"""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


# =========================================================
# SECURITY
# =========================================================

SECRET_KEY = "PASTE_YOUR_SECRET_KEY_HERE"

DEBUG = True

ALLOWED_HOSTS = [
    "dsexpresskh.com",
    "www.dsexpresskh.com",
    "127.0.0.1",
    "localhost",
]
CSRF_TRUSTED_ORIGINS = [
    "https://dsexpresskh.com",
    "https://www.dsexpresskh.com",
]

CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SECURE = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# =========================================================
# APPLICATIONS
# =========================================================

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    # Your apps
    "accounts",
    "masterdata",
    "orders",
    "provinceops",
    "returnshop",
    "provincecod",
    "deliverpp",
    "shipdispatch",
    "pickupbooking.apps.PickupBookingConfig",
    "reports",
    "inventory.apps.InventoryConfig",
    "customerportal",
    "financeops",
    "invoices",
]


# =========================================================
# MIDDLEWARE
# =========================================================

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",

    "config.middleware.InternalLoginRequiredMiddleware",
    "customerportal.middleware.SellerPortalActivityMiddleware",

    "django.contrib.messages.middleware.MessageMiddleware",
    "config.middleware.SystemLockMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]


# =========================================================
# URL / WSGI
# =========================================================

ROOT_URLCONF = "config.urls"

WSGI_APPLICATION = "config.wsgi.application"


# =========================================================
# TEMPLATES
# =========================================================

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            BASE_DIR / "templates",
        ],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]


# =========================================================
# DATABASE
# =========================================================

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}


# =========================================================
# PASSWORD VALIDATION
# =========================================================

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {
            "min_length": 4,
        },
    },
]


# =========================================================
# LANGUAGE / TIMEZONE
# =========================================================

LANGUAGE_CODE = "en-us"

TIME_ZONE = "Asia/Phnom_Penh"

USE_I18N = True

USE_TZ = True


# =========================================================
# STATIC / MEDIA
# =========================================================

STATIC_URL = "static/"

STATICFILES_DIRS = [
    BASE_DIR / "static",
]

STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Stock In can upload several product photos in one request.
# Nginx is configured separately to allow up to 50 MB per request.
DATA_UPLOAD_MAX_MEMORY_SIZE = 50 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

TELEGRAM_DS_TEAM_BOT_TOKEN = "8022902036:AAHSJkKgMCWFwWeSBWd7oTM48RlQyJiHe_M"
TELEGRAM_DS_TEAM_CHAT_ID = "-5060955651"
TELEGRAM_APPROVER_IDS = ["995358226"]

TELEGRAM_BOOKING_BOT_TOKEN = "8672231505:AAFBoeeBRssw75wCdTDTWZkrrdK5ZK8ZARc"
TELEGRAM_BOOKING_CHAT_ID = "-5250601328"

ORDER_COD_OVERRIDE_PASSWORD = "1234"

LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/accounts/login/"

# Keep seller portal login for up to 10 years
SESSION_COOKIE_AGE = 60 * 60 * 24 * 365 * 10

# Refresh the expiry whenever the customer uses the website
SESSION_SAVE_EVERY_REQUEST = True

# Do not logout when browser closes
SESSION_EXPIRE_AT_BROWSER_CLOSE = False

# Seller portal middleware timeout
SELLER_PORTAL_SESSION_TIMEOUT = 60 * 60 * 24 * 365 * 10


# DS shipper web app
import os as _shipdispatch_os
SHIPDISPATCH_COLLECTION_MINUTES = 20
SHIPDISPATCH_PHOTO_HOURS = 48
SHIPDISPATCH_BOT_TOKEN = _shipdispatch_os.environ.get("SHIPDISPATCH_BOT_TOKEN", "")
SHIPDISPATCH_CHAT_ID = _shipdispatch_os.environ.get("SHIPDISPATCH_CHAT_ID", "")

SHIPDISPATCH_EVENING_START_HOUR = 17  # Local time, 24-hour integer (13–23)

SHIPDISPATCH_PROOF_CHAT_ID = _shipdispatch_os.environ.get("SHIPDISPATCH_PROOF_CHAT_ID", "")
