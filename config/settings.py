import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Muat .env untuk pengembangan lokal. Di produksi, environment dari proses
# tetap menang karena load_dotenv tidak menimpa variabel yang sudah ada.
load_dotenv(os.getenv("DJANGO_ENV_FILE", str(BASE_DIR / ".env")))


def _required_env(name):
    value = os.getenv(name)
    if value is None or not value.strip():
        raise ImproperlyConfigured(
            f"{name} wajib diatur secara eksplisit; konfigurasi tidak boleh menebak nilai aman."
        )
    return value.strip()


DEBUG_RAW = _required_env("DJANGO_DEBUG")
if DEBUG_RAW not in {"0", "1"}:
    raise ImproperlyConfigured("DJANGO_DEBUG harus bernilai 0 atau 1 (bukan teks lain).")
DEBUG = DEBUG_RAW == "1"
SECRET_KEY = _required_env("DJANGO_SECRET_KEY")
if not DEBUG and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY produksi wajib minimal 50 karakter dan tidak memakai nilai contoh."
    )
if not DEBUG and not os.getenv("DJANGO_ALLOWED_HOSTS", "").strip():
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS wajib diatur saat DJANGO_DEBUG=0.")
ALLOWED_HOSTS = [host for host in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if host]

# Hasher cepat hanya untuk suite tes (dipilih lewat env). Produksi tetap
# memakai PBKDF2 bawaan Django supaya kata sandi tidak disimpan lemah;
# flag yang nyasar ter-set di produksi ditolak keras, bukan diabaikan.
if os.getenv("DJANGO_FAST_HASHER") == "1":
    if not DEBUG:
        raise ImproperlyConfigured(
            "DJANGO_FAST_HASHER hanya boleh aktif saat DJANGO_DEBUG=1 (suite tes)."
        )
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.forms",
    "rest_framework",
    "rest_framework.authtoken",
    "tenancy",
    "finance",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Menyajikan STATIC_ROOT di produksi tanpa reverse proxy; di DEBUG
    # Django yang tetap menyajikan file statis.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "tenancy.security.SessionIdleTimeoutMiddleware",
    "tenancy.security.AdminPolicyMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "tenancy.middleware.TenantContextMiddleware",
    "tenancy.audit_middleware.AuditRequestMiddleware",
]

ROOT_URLCONF = "config.urls"
FORM_RENDERER = "django.forms.renderers.TemplatesSetting"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "tenancy" / "templates", BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {
        "libraries": {
            "number_format": "tenancy.templatetags.number_format",
        },
        "context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "tenancy.context_processors.shell_context",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# PostgreSQL adalah database pengembangan dan produksi. SQLite hanya jalur
# cadangan lewat DB_ENGINE=sqlite. Set DB_ENGINE lewat environment/.env.
DB_ENGINE = os.getenv("DB_ENGINE", "postgresql").lower()
if DB_ENGINE in {"postgres", "postgresql"}:
    # Produksi wajib menetapkan password DB secara eksplisit; pengembangan
    # lokal boleh kosong (PostgreSQL trust di localhost).
    DB_PASSWORD = _required_env("DB_PASSWORD") if not DEBUG else os.getenv("DB_PASSWORD", "")
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME", "shroom"),
        "USER": os.getenv("DB_USER", "shroom"),
        "PASSWORD": DB_PASSWORD,
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "5432"),
        # Koneksi dipertahankan antar request agar tidak membuka koneksi baru
        # di setiap request; pemeriksaan kesehatan menjaga koneksi mati tidak dipakai.
        "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "60")),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {"connect_timeout": int(os.getenv("DB_CONNECT_TIMEOUT", "5"))},
    }}
elif DB_ENGINE in {"sqlite", "sqlite3"}:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }}
else:
    raise ImproperlyConfigured(
        f"DB_ENGINE tidak dikenal: {DB_ENGINE!r}. Pakai postgresql atau sqlite."
    )

# Throttle autentikasi harus memakai cache bersama di produksi. Isi
# DJANGO_CACHE_URL (mis. redis://127.0.0.1:6379/1) agar penghitung atomik
# berlaku lintas worker. Tanpa itu, cache lokal hanya cocok untuk pengembangan.
CACHE_URL = os.getenv("DJANGO_CACHE_URL", "").strip()
if CACHE_URL:
    CACHES = {"default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": CACHE_URL,
        "KEY_PREFIX": "shroom",
        "TIMEOUT": 300,
    }}
else:
    CACHES = {"default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "shroom-locmem",
    }}
if not DEBUG and not CACHE_URL:
    raise ImproperlyConfigured("DJANGO_CACHE_URL wajib diatur saat DJANGO_DEBUG=0 agar throttle autentikasi memakai cache bersama.")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "id"
TIME_ZONE = "Asia/Jakarta"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Berkas unggahan pengguna (bukti transfer portal). Berkas **tidak** dilayani
# Django: hanya view terlindungi yang boleh membacanya (lihat config/urls.py).
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
STATIC_VERSION = os.getenv("STATIC_VERSION", "20261216b")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"
SECURE_SSL_REDIRECT = os.getenv("DJANGO_SECURE_SSL_REDIRECT", "0" if DEBUG else "1") == "1"
SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_SECURE_HSTS_SECONDS", "0" if DEBUG else "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", "0") == "1"
SECURE_CONTENT_TYPE_NOSNIFF = True
if os.getenv("DJANGO_SECURE_PROXY_SSL_HEADER", "0") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_SAVE_EVERY_REQUEST = False
# Sesi web biasa 8 jam; sesi admin lebih pendek dan berakhir saat browser ditutup.
SESSION_COOKIE_AGE = int(os.getenv("DJANGO_SESSION_COOKIE_AGE", "28800"))
SESSION_IDLE_TIMEOUT_SECONDS = int(os.getenv("DJANGO_SESSION_IDLE_TIMEOUT_SECONDS", "1800"))
DJANGO_ADMIN_SESSION_IDLE_TIMEOUT_SECONDS = int(os.getenv("DJANGO_ADMIN_SESSION_IDLE_TIMEOUT_SECONDS", "900"))
DJANGO_ADMIN_SESSION_EXPIRE_AT_BROWSER_CLOSE = os.getenv(
 "DJANGO_ADMIN_SESSION_EXPIRE_AT_BROWSER_CLOSE", "0" if DEBUG else "1"
) == "1"
SESSION_EXPIRE_AT_BROWSER_CLOSE = os.getenv("DJANGO_SESSION_EXPIRE_AT_BROWSER_CLOSE", "0") == "1"
if SESSION_COOKIE_AGE <= 0:
 raise ImproperlyConfigured("DJANGO_SESSION_COOKIE_AGE harus lebih dari 0 detik.")
if SESSION_IDLE_TIMEOUT_SECONDS < 0:
 raise ImproperlyConfigured("DJANGO_SESSION_IDLE_TIMEOUT_SECONDS tidak boleh negatif.")
if DJANGO_ADMIN_SESSION_IDLE_TIMEOUT_SECONDS < 0:
 raise ImproperlyConfigured("DJANGO_ADMIN_SESSION_IDLE_TIMEOUT_SECONDS tidak boleh negatif.")
REGISTRATION_EMAIL_VERIFICATION_REQUIRED = os.getenv(
    "REGISTRATION_EMAIL_VERIFICATION_REQUIRED", "0" if DEBUG else "1"
) == "1"
REGISTRATION_EMAIL_VERIFICATION_MAX_AGE = int(os.getenv("REGISTRATION_EMAIL_VERIFICATION_MAX_AGE", "86400"))
PASSWORD_RESET_TIMEOUT = int(os.getenv("PASSWORD_RESET_TIMEOUT", "3600"))
EMAIL_BACKEND = os.getenv("DJANGO_EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.getenv("DJANGO_EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("DJANGO_EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("DJANGO_EMAIL_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("DJANGO_EMAIL_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("DJANGO_EMAIL_USE_TLS", "1") == "1"
DEFAULT_FROM_EMAIL = os.getenv("DJANGO_DEFAULT_FROM_EMAIL", "noreply@miselium.local")

LOGIN_MAX_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
LOGIN_USER_MAX_ATTEMPTS = int(os.getenv("LOGIN_USER_MAX_ATTEMPTS", "20"))
LOGIN_IP_MAX_ATTEMPTS = int(os.getenv("LOGIN_IP_MAX_ATTEMPTS", "50"))
LOGIN_LOCKOUT_SECONDS = int(os.getenv("LOGIN_LOCKOUT_SECONDS", "900"))
AUTH_THROTTLE_WINDOW_SECONDS = int(os.getenv("AUTH_THROTTLE_WINDOW_SECONDS", str(LOGIN_LOCKOUT_SECONDS)))
TRUSTED_PROXY_COUNT = int(os.getenv("TRUSTED_PROXY_COUNT", "0"))
if not DEBUG and os.getenv("DJANGO_SECURE_PROXY_SSL_HEADER", "0") == "1" and TRUSTED_PROXY_COUNT <= 0:
 raise ImproperlyConfigured(
 "TRUSTED_PROXY_COUNT wajib lebih dari 0 saat header proxy SSL dipercaya di produksi."
 )
REGISTRATION_RATE_MAX_ATTEMPTS = int(os.getenv("REGISTRATION_RATE_MAX_ATTEMPTS", "10"))
REGISTRATION_RATE_WINDOW_SECONDS = int(os.getenv("REGISTRATION_RATE_WINDOW_SECONDS", "3600"))
VERIFICATION_RESEND_MAX_ATTEMPTS = int(os.getenv("VERIFICATION_RESEND_MAX_ATTEMPTS", "3"))
VERIFICATION_RESEND_WINDOW_SECONDS = int(os.getenv("VERIFICATION_RESEND_WINDOW_SECONDS", "900"))
PASSWORD_RESET_RATE_MAX_ATTEMPTS = int(os.getenv("PASSWORD_RESET_RATE_MAX_ATTEMPTS", "3"))
PASSWORD_RESET_RATE_WINDOW_SECONDS = int(os.getenv("PASSWORD_RESET_RATE_WINDOW_SECONDS", "900"))
API_TOKEN_MAX_AGE_DAYS = int(os.getenv("API_TOKEN_MAX_AGE_DAYS", "30"))

# Django Admin dimatikan secara default di produksi. Aktifkan hanya bila
# diperlukan dan batasi ke superuser atau daftar staf yang eksplisit.
DJANGO_ADMIN_ENABLED = os.getenv("DJANGO_ADMIN_ENABLED", "1" if DEBUG else "0") == "1"
DJANGO_ADMIN_REQUIRE_SUPERUSER = os.getenv("DJANGO_ADMIN_REQUIRE_SUPERUSER", "1") == "1"
DJANGO_ADMIN_ALLOWED_USERS = tuple(
    item.strip() for item in os.getenv("DJANGO_ADMIN_ALLOWED_USERS", "").split(",") if item.strip()
)

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "tenancy.auth.ExpiringTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
}

# Logging dasar: konsol untuk proses, berkas berotasi untuk ERROR/WARNING
# di produksi. Pengganti monitoring penuh (Sentry/lainnya) masih terbuka.
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {"format": "{levelname} {asctime} {name} {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "verbose"},
        "error_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": LOG_DIR / "error.log",
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 5,
            "formatter": "verbose",
            "level": "WARNING",
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django": {
            "handlers": ["console", "error_file"],
            "level": os.getenv("DJANGO_LOG_LEVEL", "INFO"),
            "propagate": False,
        },
        "django.request": {
            "handlers": ["console", "error_file"],
            "level": "ERROR",
            "propagate": False,
        },
    },
}
