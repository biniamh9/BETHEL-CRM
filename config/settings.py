"""Settings for the Bethel Eritrean Church CRM.

All secrets come from environment variables (see .env.example).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

try:  # load .env in local development
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).lower() in ("1", "true", "yes", "on")


# Vercel sets VERCEL=1 (and VERCEL_ENV, VERCEL_URL, ...) both while building and at runtime.
ON_VERCEL = bool(os.environ.get("VERCEL"))

DEBUG = env_bool("DEBUG", not ON_VERCEL)  # never debug on Vercel unless DEBUG=True is set on purpose
SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-insecure-key-change-me"


def env_list(name, default=""):
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")
if ON_VERCEL:
    # every *.vercel.app address (production, previews) plus any custom domain from VERCEL_* vars
    ALLOWED_HOSTS += [".vercel.app"]
    CSRF_TRUSTED_ORIGINS += ["https://*.vercel.app"]
    for var in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
        host = os.environ.get(var)
        if host:
            ALLOWED_HOSTS.append(host)
            CSRF_TRUSTED_ORIGINS.append(f"https://{host}")

# Vercel terminates TLS and forwards the public hostname to Django.
USE_X_FORWARDED_HOST = ON_VERCEL

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "accounts",
    "ministries",
    "fundraising",
    "events",
    "resources",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "core.middleware.DatabaseConfigCheck",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "core.middleware.PortalNoStore",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

try:  # serve static files in production without a separate server
    import whitenoise  # noqa: F401

    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "core.storage.FallbackStaticFilesStorage"},
    }
except ImportError:
    pass

import sys  # noqa: E402

if "test" in sys.argv[1:2]:  # tests don't run collectstatic, so skip the hashed-filename manifest
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.church",
                "core.context_processors.public_navigation",
                "core.context_processors.public_hero_images",
                "core.context_processors.public_page_content",
                "core.context_processors.social_sharing",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Database: SQLite on your computer; your Supabase Postgres database on Vercel.
# See config/database.py for which environment variables are read.
from config.database import database_settings, find_database_url  # noqa: E402

DATABASE_URL_VARIABLE, DATABASE_URL = find_database_url()
if DATABASE_URL:
    DATABASES = {"default": database_settings(DATABASE_URL, serverless=ON_VERCEL)}
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "core:portal"
LOGOUT_REDIRECT_URL = "core:home"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_USE_SESSIONS = True
CSRF_FAILURE_VIEW = "core.views.csrf_failure"
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "bethel-public-form-throttles",
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/New_York"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
# Optimized photographs committed to images/ are published for the activity gallery.
if (BASE_DIR / "images").is_dir():
    STATICFILES_DIRS.append(("activity-images", BASE_DIR / "images"))
# If the collected files/manifest aren't bundled into the Vercel function, fall back to
# serving straight from ./static with plain names instead of failing every page with a 500.
WHITENOISE_USE_FINDERS = ON_VERCEL

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Uploaded resource files. They're never served publicly: downloads go through a
# permission-checked view. Locally they live in ./media. Vercel's disk is read-only,
# so set the SUPABASE_S3_* variables to store files in a private Supabase Storage
# bucket. Until then, uploads are switched off on Vercel and people add links instead.
MEDIA_ROOT = BASE_DIR / "media"
UPLOADS_ENABLED = bool(os.environ.get("SUPABASE_S3_BUCKET")) or not ON_VERCEL
# Vercel Functions accept request bodies up to 4.5 MB, so keep uploads under that there.
MAX_UPLOAD_MB = 4 if ON_VERCEL else 25
MEDIA_URL = "/media/"
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 30 * 1024 * 1024

if os.environ.get("SUPABASE_S3_BUCKET"):
    _storages = globals().get("STORAGES", {"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}})
    _storages["default"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": os.environ["SUPABASE_S3_BUCKET"],
            "endpoint_url": os.environ["SUPABASE_S3_ENDPOINT"],  # https://<project>.supabase.co/storage/v1/s3
            "region_name": os.environ.get("SUPABASE_S3_REGION", "us-east-1"),
            "access_key": os.environ["SUPABASE_S3_ACCESS_KEY"],
            "secret_key": os.environ["SUPABASE_S3_SECRET_KEY"],
            "default_acl": None,
            "querystring_auth": True,  # private bucket, short-lived signed links
            "querystring_expire": 300,
            "file_overwrite": False,
        },
    }
    STORAGES = _storages

# Email (password resets, receipts). Console backend prints to the terminal locally.
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "Bethel Eritrean Church <no-reply@example.org>")
CRON_SECRET = os.environ.get("CRON_SECRET", "")

# Apple Wallet membership cards. Certificate/key values are base64-encoded PEM files.
APPLE_WALLET_PASS_TYPE_ID = os.environ.get("APPLE_WALLET_PASS_TYPE_ID", "")
APPLE_WALLET_TEAM_ID = os.environ.get("APPLE_WALLET_TEAM_ID", "")
APPLE_WALLET_CERTIFICATE_BASE64 = os.environ.get("APPLE_WALLET_CERTIFICATE_BASE64", "")
APPLE_WALLET_PRIVATE_KEY_BASE64 = os.environ.get("APPLE_WALLET_PRIVATE_KEY_BASE64", "")
APPLE_WALLET_PRIVATE_KEY_PASSWORD = os.environ.get("APPLE_WALLET_PRIVATE_KEY_PASSWORD", "")
APPLE_WALLET_WWDR_CERTIFICATE_BASE64 = os.environ.get("APPLE_WALLET_WWDR_CERTIFICATE_BASE64", "")

# Stripe online giving. Leave blank to show only offline giving options.
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_PUBLISHABLE_KEY = os.environ.get("STRIPE_PUBLISHABLE_KEY", "")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

# Church details shown on receipts and the public giving page.
def _clean_church_name(value):
    """Keep retired organization wording out of rendered copy and receipts."""
    cleaned = value
    for retired_name in (
        "Bethel Eritrean Alliance Church Atlanta",
        "Bethel Eritrean Alliance Church",
        "Bethel Eritrean Church of Atlanta",
        "Bethel Eritrean Church Atlanta",
    ):
        cleaned = cleaned.replace(retired_name, "Bethel Eritrean Church")
    return cleaned.replace("Alliance", "").replace("  ", " ").strip()


CHURCH = {
    "name": _clean_church_name(os.environ.get("CHURCH_NAME", "Bethel Eritrean Church")),
    "short_name": "Bethel Eritrean Church",
    "tigrinya_name": "ቤትኤል ቤተክርስትያን ኤርትራውያን ኣትላንታ",
    "address": os.environ.get("CHURCH_ADDRESS", "5915 Lawrenceville Hwy, Tucker, GA 30084"),
    "email": os.environ.get("CHURCH_EMAIL", "bethelatlanta26@gmail.com"),
    "phone": os.environ.get("CHURCH_PHONE", "404-723-4407"),
    "ein": os.environ.get("CHURCH_EIN", "20-0604532"),
    "zelle": os.environ.get("CHURCH_ZELLE", "678-974-6608"),
    "check_payable_to": _clean_church_name(os.environ.get("CHURCH_CHECK_PAYABLE", "Bethel Eritrean Church")),
    "gofundme_url": os.environ.get(
        "GOFUNDME_URL",
        "https://www.gofundme.com/f/building-a-home-for-bethel-eritrean-church-in-atlanta",
    ),
    "mailing_address": os.environ.get("CHURCH_MAILING_ADDRESS", "5915 Lawrenceville Hwy, Tucker, GA 30084"),
    "founded": 2001,
    "anniversary_years": 25,
    "anniversary_date": "June 2026",
}

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    SECURE_CONTENT_TYPE_NOSNIFF = True

# Send errors to the console so they appear in Vercel's Runtime Logs.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {"django": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO"), "propagate": False}},
}
