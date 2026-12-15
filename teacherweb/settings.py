"""Settings for the Django-only Teacher Web application."""
import hashlib
import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"
if ENV_FILE.exists():
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))
ON_VERCEL = bool(os.environ.get("VERCEL"))
DEBUG = os.environ.get("DJANGO_DEBUG", "0" if ON_VERCEL else "1") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY and ON_VERCEL and os.environ.get("DATABASE_URL"):
    # Alohida kalit kiritilmagan bo‘lsa, uni faqat serverga ma’lum bo‘lgan baza manzilidan (paroli bilan) hosil qilamiz.
    SECRET_KEY = hashlib.sha256(b"teacherweb-secret-key:" + os.environ["DATABASE_URL"].encode()).hexdigest()
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY muhit o‘zgaruvchisini kiriting.")
    SECRET_KEY = "local-development-key-change-before-deploy"
ALLOWED_HOSTS = [host.strip() for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if host.strip()]
# Vercel har bir deploy manzilini shu o‘zgaruvchilarda beradi. O‘z domeningizni DJANGO_ALLOWED_HOSTS ga qo‘shing.
ALLOWED_HOSTS += [os.environ[name] for name in ("VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_BRANCH_URL", "VERCEL_URL") if os.environ.get(name)]
if ON_VERCEL:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
# Har bir production deployning vaqtinchalik manzili eski holatida qotib qoladi, shuning uchun asosiy manzilga yo‘naltiriladi.
CANONICAL_HOST = os.environ.get("VERCEL_PROJECT_PRODUCTION_URL", "") if os.environ.get("VERCEL_ENV") == "production" else ""
DEPLOYMENT_HOSTS = ({os.environ.get("VERCEL_URL"), os.environ.get("VERCEL_BRANCH_URL")} - {None, "", CANONICAL_HOST}) if CANONICAL_HOST else set()
# HTTPS proksi ortida ishlaganda, masalan: https://maktab.example.uz
CSRF_TRUSTED_ORIGINS = [origin.strip() for origin in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if origin.strip()]

# Jonli darslar (LiveKit SFU). LIVEKIT_URL brauzer ulanadigan manzil, LIVEKIT_API_URL esa
# Django serveri LiveKit’ga murojaat qiladigan ichki manzil (bo‘sh bo‘lsa LIVEKIT_URL ishlatiladi).
LIVEKIT_URL = os.environ.get("LIVEKIT_URL", "")
LIVEKIT_API_URL = os.environ.get("LIVEKIT_API_URL", "") or LIVEKIT_URL
LIVEKIT_API_KEY = os.environ.get("LIVEKIT_API_KEY", "")
LIVEKIT_API_SECRET = os.environ.get("LIVEKIT_API_SECRET", "")

# Dars yozuvlari uchun S3 turidagi xotira. RECORDING_S3_* berilmasa, Neon bazasi bilan birga keladigan xotira (AWS_*) ishlatiladi.
_OWN_S3 = bool(os.environ.get("RECORDING_S3_ENDPOINT"))
_S3_NAMES = {name: f"RECORDING_S3_{name.upper()}" for name in ("endpoint", "region", "key", "secret")} if _OWN_S3 else {
    "endpoint": "AWS_ENDPOINT_URL_S3", "region": "AWS_REGION", "key": "AWS_ACCESS_KEY_ID", "secret": "AWS_SECRET_ACCESS_KEY"}
RECORDING_S3 = {name: os.environ.get(variable, "") for name, variable in _S3_NAMES.items()} | {
    "bucket": os.environ.get("RECORDING_S3_BUCKET", "teacher-web-recordings")}
# Neon bepul tarifi: 5 GB joy va oyiga 5 GB trafik (baza bilan umumiy, oshsa butun sayt to‘xtaydi), shuning uchun zaxira bilan.
RECORDING_STORAGE_LIMIT = int(float(os.environ.get("RECORDING_STORAGE_GB", "9" if _OWN_S3 else "4.5")) * 1000**3)
RECORDING_TRAFFIC_LIMIT = int(float(os.environ.get("RECORDING_TRAFFIC_GB", "0" if _OWN_S3 else "4")) * 1000**3)  # 0 — cheklovsiz

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "school",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "teacherweb.middleware.CanonicalHostMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "teacherweb.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"], "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.debug", "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "teacherweb.wsgi.application"
ASGI_APPLICATION = "teacherweb.asgi.application"
if os.environ.get("DATABASE_URL"):
    # Pooler (PgBouncer) orqali ulanishda server kursorlari ishlamaydi.
    DATABASES = {"default": dj_database_url.parse(os.environ["DATABASE_URL"]) | {"DISABLE_SERVER_SIDE_CURSORS": True}}
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": os.environ.get("DJANGO_DB_PATH", str(BASE_DIR / "db.sqlite3"))}}
AUTH_USER_MODEL = "school.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "uz"
TIME_ZONE = "Asia/Tashkent"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = True  # collectstatic qilinmagan bo‘lsa ham uslub va skriptlar ochiladi
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "uploads"
FILE_UPLOADS = not ON_VERCEL  # Vercel diskiga yozib bo‘lmaydi: tashqi xotira ulanmaguncha fayl maydonlari yashiriladi
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"
