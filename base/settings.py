"""
Django settings for JDPROTEAM.

Supports development and production environments
through environment variables.

Django version: 6.0.2.
"""

import os

from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


# ==========================================================
# BASE DIRECTORY
# ==========================================================


BASE_DIR = Path(__file__).resolve().parent.parent


# ==========================================================
# ENVIRONMENT HELPERS
# ==========================================================


def env_bool(name, default=False):

    value = os.environ.get(name)

    if value is None:
        return default

    value = value.strip().lower()

    if value in ("true", "1", "yes", "on"):
        return True

    if value in ("false", "0", "no", "off"):
        return False

    raise ImproperlyConfigured(
        f"Invalid boolean value for {name}."
    )


def env_list(name, default=""):

    return [
        value.strip()
        for value in os.environ.get(name, default).split(",")
        if value.strip()
    ]


# ==========================================================
# ENVIRONMENT
# ==========================================================


DEBUG = env_bool(
    "DJANGO_DEBUG",
    default=False,
)

SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "",
)

if not SECRET_KEY.strip():
    raise ImproperlyConfigured(
        "The DJANGO_SECRET_KEY environment variable is required."
    )


ALLOWED_HOSTS = env_list(
    "DJANGO_ALLOWED_HOSTS",
    default="localhost,127.0.0.1,[::1]" if DEBUG else "",
)

if not DEBUG and not ALLOWED_HOSTS:
    raise ImproperlyConfigured(
        "DJANGO_ALLOWED_HOSTS is required in production."
    )


CSRF_TRUSTED_ORIGINS = env_list(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
)


# ==========================================================
# APPLICATION DEFINITION
# ==========================================================


INSTALLED_APPS = [
    "core.admin_apps.JDProTeamAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    "base",
    "users",
    "projects.apps.ProjectsConfig",
    "roles.apps.RolesConfig",
    "assignments.apps.AssignmentsConfig",
    "tasks.apps.TasksConfig",
    "messaging.apps.MessagingConfig",
    "core",

    "tailwind",
    "theme",

    "widget_tweaks",
]


# ==========================================================
# MIDDLEWARE
# ==========================================================


MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]


# ==========================================================
# URL CONFIGURATION
# ==========================================================


ROOT_URLCONF = "base.urls"


# ==========================================================
# TEMPLATES
# ==========================================================


TEMPLATES = [
    {
        "BACKEND": (
            "django.template.backends.django.DjangoTemplates"
        ),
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


# ==========================================================
# WSGI APPLICATION
# ==========================================================


WSGI_APPLICATION = "base.wsgi.application"


# ==========================================================
# DATABASE
# ==========================================================


DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": Path(
            os.environ.get(
                "DJANGO_DB_PATH",
                str(BASE_DIR / "db.sqlite3"),
            )
        ),
        "OPTIONS": {
            "timeout": 20,
            "transaction_mode": "IMMEDIATE",
        },
    }
}


# ==========================================================
# AUTHENTICATION
# ==========================================================


AUTH_USER_MODEL = "users.User"

LOGIN_URL = "users:login"

LOGIN_REDIRECT_URL = "projects:list"

LOGOUT_REDIRECT_URL = "users:login"


# ==========================================================
# PASSWORD VALIDATION
# ==========================================================


AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "MinimumLengthValidator"
        ),
        "OPTIONS": {
            "min_length": 12,
        },
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "CommonPasswordValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "NumericPasswordValidator"
        ),
    },
]


# ==========================================================
# SESSION SECURITY
# ==========================================================


SESSION_ENGINE = "django.contrib.sessions.backends.db"

SESSION_COOKIE_NAME = "jdproteam_sessionid"

SESSION_COOKIE_HTTPONLY = True

SESSION_COOKIE_SECURE = not DEBUG

SESSION_COOKIE_SAMESITE = "Lax"

SESSION_COOKIE_AGE = 60 * 60 * 8

SESSION_EXPIRE_AT_BROWSER_CLOSE = True

SESSION_SAVE_EVERY_REQUEST = False


# ==========================================================
# CSRF SECURITY
# ==========================================================


CSRF_COOKIE_NAME = "jdproteam_csrftoken"

CSRF_COOKIE_SECURE = not DEBUG

CSRF_COOKIE_HTTPONLY = True

CSRF_COOKIE_SAMESITE = "Lax"


# ==========================================================
# HTTP SECURITY HEADERS
# ==========================================================


SECURE_CONTENT_TYPE_NOSNIFF = True

SECURE_REFERRER_POLICY = "same-origin"

SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

X_FRAME_OPTIONS = "DENY"


# ==========================================================
# HTTPS SECURITY
# ==========================================================


SECURE_SSL_REDIRECT = not DEBUG

SECURE_HSTS_SECONDS = (
    0 if DEBUG
    else int(os.environ.get("DJANGO_HSTS_SECONDS", "0"))
)

SECURE_HSTS_INCLUDE_SUBDOMAINS = False

SECURE_HSTS_PRELOAD = False

SECURE_PROXY_SSL_HEADER = (
    ("HTTP_X_FORWARDED_PROTO", "https")
    if env_bool("DJANGO_TRUST_PROXY", default=False)
    else None
)


# ==========================================================
# INTERNATIONALIZATION
# ==========================================================


LANGUAGE_CODE = "en-us"

TIME_ZONE = "UTC"

USE_I18N = True

USE_TZ = True


# ==========================================================
# STATIC FILES
# ==========================================================


STATIC_URL = "/static/"

STATIC_ROOT = BASE_DIR / "staticfiles"


# ==========================================================
# DEFAULT PRIMARY KEY
# ==========================================================


DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ==========================================================
# TAILWIND CSS
# ==========================================================


TAILWIND_APP_NAME = "theme"