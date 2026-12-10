"""Ustawienia aplikacji budżetu.

Dwie bazy:
- Django (konta logowania, sesje) — mały plik SQLite w katalogu DANE_DIR,
- budżet — SQL Server, tylko przez widoki rpt.* i procedury app.* (moduł budzet.db).
"""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DANE_DIR = Path(os.environ.get("DANE_DIR", "/dane" if Path("/dane").is_dir() else BASE_DIR.parent / "dane"))
DANE_DIR.mkdir(parents=True, exist_ok=True)


def _env_bool(nazwa, domyslnie=False):
    return os.environ.get(nazwa, "1" if domyslnie else "0").strip().lower() in ("1", "true", "tak", "yes")


def _secret_key():
    """Klucz z budzet.env, a gdy pusty — trwały klucz w DANE_DIR/secret_key."""
    klucz = os.environ.get("DJANGO_SECRET_KEY", "").strip()
    if klucz:
        return klucz
    plik = DANE_DIR / "secret_key"
    if not plik.exists():
        plik.write_text(secrets.token_urlsafe(50))
        plik.chmod(0o600)
    return plik.read_text().strip()


SECRET_KEY = _secret_key()
DEBUG = _env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [
    f"{schemat}://{h}" for h in ALLOWED_HOSTS for schemat in ("http", "https") if h not in ("*",)
]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "budzet",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "budzet.middleware.BladBazyMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "budzet.context_processors.uzytkownik",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# --- konta logowania i sesje (nie dane budżetu) ---
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DANE_DIR / "aplikacja.sqlite3",
    }
}

# --- baza budżetu (SQL Server) ---
BUDZET_DB = {
    "HOST": os.environ.get("DB_HOST", "localhost"),
    "PORT": os.environ.get("DB_PORT", "1433"),
    "NAME": os.environ.get("DB_NAME", "budzet_dom"),
    "USER": os.environ.get("DB_USER", "app_frontend"),
    "PASSWORD": os.environ.get("DB_PASSWORD", ""),
    "DRIVER": os.environ.get("DB_DRIVER", "ODBC Driver 18 for SQL Server"),
    # kontener SQL Server ma certyfikat self-signed
    "TRUST_CERT": _env_bool("DB_TRUST_CERT", True),
    # nazwa programu widoczna w SQL Serverze (sesje, audyt): budzet-web albo budzet-zadania
    "APP": os.environ.get("DB_APP", "budzet-web"),
}

# zadanie nocne (kontener budzet_zadania, zadania.env)
ZADANIA = {
    "GODZINA": os.environ.get("ZADANIA_GODZINA", "03:30"),
    "MIESIECY": int(os.environ.get("ZADANIA_MIESIECY", "13")),
}


def _env_int(nazwa, domyslnie):
    try:
        return int(os.environ.get(nazwa, "").strip() or domyslnie)
    except ValueError:
        return domyslnie


# kopie zapasowe (budzet/kopie.py) — robi je zadanie nocne; foldery podłącza docker-compose.yml
KOPIE = {
    "DIR": Path(os.environ.get("KOPIE_DIR", "/kopie")),            # kopie/ obok aplikacji na NAS-ie
    "SQL_DIR": Path(os.environ.get("KOPIE_SQL_DIR", "/kopie_sql")),  # folder kopii SQL Servera widziany tutaj
    "SQL": os.environ.get("KOPIA_SQL", "").strip(),                # ten sam folder widziany przez SQL Server
    "DZIEN": _env_int("KOPIA_DZIEN", 7),                           # 1 = poniedziałek … 7 = niedziela, 0 = bez kopii
    "DNI": _env_int("KOPIA_DNI", 60),                              # ile dni trzymać kopie
    "MINIMUM": 3,                                                  # tyle najnowszych zostaje zawsze
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LOGIN_URL = "logowanie"
LOGIN_REDIRECT_URL = "przeglad"
LOGOUT_REDIRECT_URL = "logowanie"

# na telefonie logujesz się raz na 90 dni
SESSION_COOKIE_AGE = 60 * 60 * 24 * 90

LANGUAGE_CODE = "pl"
TIME_ZONE = "Europe/Warsaw"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = DANE_DIR / "static"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"konsola": {"class": "logging.StreamHandler"}},
    "loggers": {
        "budzet": {"handlers": ["konsola"], "level": "INFO"},
        # w trybie produkcyjnym (DEBUG=0) błędy 500 z pełnym śladem trafiają do logów kontenera
        "django.request": {"handlers": ["konsola"], "level": "ERROR", "propagate": False},
    },
}
