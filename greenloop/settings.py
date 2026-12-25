"""
Django settings for greenloop project.
"""

import os
import sys
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

# =========================================================
# ENVIRONMENT AND SECURITY
# =========================================================

def _env_bool(name, default):
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized not in {"true", "false", "1", "0", "yes", "no"}:
        raise ValueError(f"{name} must be a boolean value.")
    return normalized in {"true", "1", "yes"}


def _env_list(name, default=None, required=False):
    raw_value = os.getenv(name)
    if raw_value is None:
        if required:
            raise RuntimeError(f"{name} must be configured for deployment.")
        return list(default or [])
    values = [item.strip() for item in raw_value.split(",") if item.strip()]
    if required and not values:
        raise RuntimeError(f"{name} must contain at least one value for deployment.")
    return values


PRODUCTION = _env_bool("PRODUCTION", False)
DJANGO_ENV = os.getenv(
    "DJANGO_ENV",
    "production" if PRODUCTION else "development",
).strip().lower()
if DJANGO_ENV not in {"development", "production"}:
    raise RuntimeError("DJANGO_ENV must be either development or production.")
if PRODUCTION and DJANGO_ENV != "production":
    raise RuntimeError("PRODUCTION=True requires DJANGO_ENV=production.")

IS_DEPLOYMENT = DJANGO_ENV == "production"
DEBUG = _env_bool("DEBUG", not IS_DEPLOYMENT)
if IS_DEPLOYMENT and DEBUG:
    raise RuntimeError("DEBUG must be False when DJANGO_ENV=production.")

SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY is required; configure it outside source code.")
if IS_DEPLOYMENT and (
    SECRET_KEY.startswith("django-insecure-") or len(SECRET_KEY) < 50
):
    raise RuntimeError(
        "Deployment SECRET_KEY is insecure; provide a private key of at least 50 characters."
    )

MIDTRANS_CLIENT_KEY = os.getenv("MIDTRANS_CLIENT_KEY")
MIDTRANS_SERVER_KEY = os.getenv("MIDTRANS_SERVER_KEY")
MIDTRANS_IS_PRODUCTION = _env_bool("MIDTRANS_IS_PRODUCTION", False)
RAJAONGKIR_API_KEY = os.getenv("RAJAONGKIR_API_KEY")
RAJAONGKIR_BASE_URL = os.getenv(
    "RAJAONGKIR_BASE_URL",
    "https://rajaongkir.komerce.id/api/v1",
)
RAJAONGKIR_ORIGIN_ID = os.getenv("RAJAONGKIR_ORIGIN_ID", "153")
RAJAONGKIR_COURIERS = os.getenv(
    "RAJAONGKIR_COURIERS",
    "jne:jnt:sicepat:pos",
).split(":")

ALLOWED_HOSTS = _env_list(
    "ALLOWED_HOSTS",
    default=["localhost", "127.0.0.1"] if not IS_DEPLOYMENT else None,
    required=IS_DEPLOYMENT,
)
if "*" in ALLOWED_HOSTS:
    raise RuntimeError("ALLOWED_HOSTS must not contain a wildcard.")

CSRF_TRUSTED_ORIGINS = _env_list(
    "CSRF_TRUSTED_ORIGINS",
    default=[] if not IS_DEPLOYMENT else None,
    required=IS_DEPLOYMENT,
)
CORS_ALLOWED_ORIGINS = _env_list(
    "CORS_ALLOWED_ORIGINS",
    default=[] if not IS_DEPLOYMENT else None,
    required=IS_DEPLOYMENT,
)
if IS_DEPLOYMENT and any(
    not origin.startswith("https://")
    for origin in (*CSRF_TRUSTED_ORIGINS, *CORS_ALLOWED_ORIGINS)
):
    raise RuntimeError(
        "Deployment CSRF_TRUSTED_ORIGINS and CORS_ALLOWED_ORIGINS must use HTTPS origins."
    )

CORS_ALLOW_CREDENTIALS = True

# Mode demo untuk semua akun, aktif kecuali DEMO_MODE=false. Lihat scheduling/demo_mode.py.
# Tes memakai aturan lapangan biasa, kecuali yang menyalakan DEMO_MODE sendiri.
DEMO_MODE = _env_bool("DEMO_MODE", sys.argv[1:2] != ["test"])

# Cookies remain host-only. Their names and HttpOnly behavior are unchanged.
SESSION_COOKIE_SECURE = IS_DEPLOYMENT
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_SECURE = IS_DEPLOYMENT
# Keep Django's default CSRF_COOKIE_HTTPONLY=False for existing client compatibility.
# Flutter receives the masked token from /api/auth/csrf/ as JSON.
SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax").strip()
CSRF_COOKIE_SAMESITE = os.getenv("CSRF_COOKIE_SAMESITE", "Lax").strip()
for cookie_setting, cookie_value in (
    ("SESSION_COOKIE_SAMESITE", SESSION_COOKIE_SAMESITE),
    ("CSRF_COOKIE_SAMESITE", CSRF_COOKIE_SAMESITE),
):
    if cookie_value not in {"Lax", "Strict", "None"}:
        raise RuntimeError(f"{cookie_setting} must be Lax, Strict, or None.")
if IS_DEPLOYMENT and (
    SESSION_COOKIE_SAMESITE == "None" or CSRF_COOKIE_SAMESITE == "None"
):
    if not SESSION_COOKIE_SECURE or not CSRF_COOKIE_SECURE:
        raise RuntimeError("SameSite=None requires Secure cookies over HTTPS.")

# HTTPS redirect, proxy trust, and HSTS are intentionally not enabled by default:
# configure them only after confirming the deployment proxy behavior.
SECURE_SSL_REDIRECT = _env_bool("SECURE_SSL_REDIRECT", False)


INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'scheduling',
    'accounts.apps.AccountsConfig',
    'courier',
    'waste_reward.apps.WasteRewardConfig',
    'catalog',
    'media_storage.apps.MediaStorageConfig',
    'corsheaders',

]

MIDDLEWARE = [
    'accounts.local_cors.LocalFlutterCorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'accounts.local_cors.LocalFlutterCsrfMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'courier.middleware.CourierApprovalMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'greenloop.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'catalog.context_processors.cart_count',
                'scheduling.demo_mode.demo_mode',
            ],
        },
    },
]

WSGI_APPLICATION = 'greenloop.wsgi.application'

# =========================================================
# DATABASE
# =========================================================

if IS_DEPLOYMENT:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DB_NAME'),
            'USER': os.getenv('DB_USER'),
            'PASSWORD': os.getenv('DB_PASSWORD'),
            'HOST': os.getenv('DB_HOST'),
            'PORT': os.getenv('DB_PORT'),
            'OPTIONS': {
                'options': f"-c search_path={os.getenv('SCHEMA', 'public')}"
            }
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

# =========================================================
# PASSWORD VALIDATION
# =========================================================

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'
    },
]

# =========================================================
# INTERNATIONALIZATION
# =========================================================

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'Asia/Jakarta'

USE_I18N = True

USE_TZ = True

# =========================================================
# STATIC FILES
# =========================================================

STATIC_URL = 'static/'

STATICFILES_DIRS = [
    BASE_DIR / 'static'
]

STATIC_ROOT = BASE_DIR / 'staticfiles'

STORAGES = {
    # Disk container PWS dibuat ulang setiap deploy, jadi unggahan disimpan di database.
    "default": {
        "BACKEND": "media_storage.storage.DatabaseMediaStorage",
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

# PWS rebuilds the application container on deployment, so STATIC_ROOT may not
# exist when Gunicorn starts. Serve source static files through WhiteNoise's
# finders in production instead of requiring a post-start collectstatic step.
if IS_DEPLOYMENT:
    WHITENOISE_USE_FINDERS = True
    STORAGES["staticfiles"]["BACKEND"] = (
        "django.contrib.staticfiles.storage.StaticFilesStorage"
    )

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'checkout_console': {'class': 'logging.StreamHandler'},
    },
    'loggers': {
        'catalog.checkout': {
            'handlers': ['checkout_console'],
            'level': 'ERROR',
            'propagate': False,
        },
    },
}

MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')

# =========================================================
# AUTHENTICATION & REDIRECTS
# =========================================================

# Mengarahkan user jika mencoba mengakses halaman login biasa
LOGIN_URL = 'login'  # Sesuaikan dengan name url login kamu di app accounts

# Setelah login sukses, otomatis masuk ke Dashboard Mitra
LOGIN_REDIRECT_URL = '/scheduling/dashboard/'

# Setelah logout, kembali ke halaman utama (home)
LOGOUT_REDIRECT_URL = '/'
