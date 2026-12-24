# SPDX-License-Identifier: EUPL-1.2
"""Django-Einstellungen. Jeder Wert kommt aus einer Umgebungsvariablen `SC_*` (01 §7, E2).

Es gibt keine eingebauten Hosts, Pfade oder Konten. Fehlt eine Pflichtvariable, bricht der Start
mit `ImproperlyConfigured` ab, statt mit einem stillen Ersatzwert zu laufen.
"""

import os
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

PAKET = Path(__file__).resolve().parent

DB_URL_VORGABE = "postgres://schwabencode@db/schwabencode"


def pflicht(name: str) -> str:
    """Wert einer Pflichtvariablen; leer oder nicht gesetzt ist ein Konfigurationsfehler."""
    wert = os.environ.get(name, "").strip()
    if not wert:
        raise ImproperlyConfigured(f"Umgebungsvariable {name} fehlt (Pflicht, 01 §7)")
    return wert


def wahlweise(name: str, vorgabe: str = "") -> str:
    return os.environ.get(name, vorgabe).strip() or vorgabe


# Zerlegt ohne urllib: Netzmodule gehören nur in forgejo.py, llm.py und kanaele.py (01 §6, A8).
_DB_URL = re.compile(
    r"postgres(?:ql)?://(?:(?P<nutzer>[^:@/]*)(?::(?P<passwort>[^@/]*))?@)?"
    r"(?P<host>[^:/?#]+)(?::(?P<port>\d+))?/(?P<name>[^/?#]+)"
)
_BASIS_URL = re.compile(
    r"(?P<schema>[a-z][a-z0-9+.-]*)://(?:[^@/]*@)?(?P<host>\[[^\]]+\]|[^:/?#]+)(?::(?P<port>\d+))?",
    re.I,
)
_PROZENT = re.compile(r"(?:%[0-9A-Fa-f]{2})+")


def _entschluesseln(teil: str | None) -> str:
    """Prozentkodierung (%40, %C3%A4 usw.) in Nutzer, Passwort und Name auflösen, als UTF-8."""
    if not teil:
        return ""
    return _PROZENT.sub(lambda m: bytes.fromhex(m.group(0).replace("%", "")).decode(), teil)


def _basis(basis_url: str) -> re.Match[str]:
    treffer = _BASIS_URL.match(basis_url.strip())
    if treffer is None:
        raise ImproperlyConfigured("SC_BASIS_URL enthält keinen Host")
    return treffer


def herkunft(basis_url: str) -> str:
    """Origin (Schema, Host, Port) der öffentlichen Adresse für `CSRF_TRUSTED_ORIGINS`."""
    t = _basis(basis_url)
    port = f":{t['port']}" if t["port"] else ""
    return f"{t['schema'].lower()}://{t['host'].lower()}{port}"


def datenbank_aus_url(url: str) -> dict[str, object]:
    """Zerlegt die Datenbank-URL (Form in 01 §7) in einen Eintrag für `DATABASES`.

    Nutzer, Passwort und Port dürfen fehlen; Prozentkodierung wird aufgelöst.
    """
    treffer = _DB_URL.fullmatch(url.strip())
    if treffer is None:
        raise ImproperlyConfigured(
            "SC_DB_URL: erwartet Schema postgres, Host und Datenbankname (Form siehe 01 §7)"
        )
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _entschluesseln(treffer["name"]),
        "USER": _entschluesseln(treffer["nutzer"]),
        "PASSWORD": _entschluesseln(treffer["passwort"]),
        "HOST": treffer["host"],
        "PORT": treffer["port"] or "",
    }


def erlaubte_hosts(liste: str, basis_url: str) -> list[str]:
    """`SC_ERLAUBTE_HOSTS` kommagetrennt, sonst der Host aus `SC_BASIS_URL`."""
    hosts = [h.strip() for h in liste.split(",") if h.strip()]
    if hosts:
        return hosts
    # IPv6 bleibt in Klammern, so erwartet es Django in ALLOWED_HOSTS.
    return [_basis(basis_url)["host"].lower()]


SECRET_KEY = pflicht("SC_GEHEIMSCHLUESSEL")
SC_DATENSCHLUESSEL = pflicht("SC_DATENSCHLUESSEL")
SC_BASIS_URL = pflicht("SC_BASIS_URL")
SC_ANZEIGENAME = wahlweise("SC_ANZEIGENAME", "Schwabencode")
SC_OAUTH_FORGEJO_URL = pflicht("SC_OAUTH_FORGEJO_URL")
SC_OAUTH_CLIENT_ID = pflicht("SC_OAUTH_CLIENT_ID")
SC_OAUTH_CLIENT_SECRET = pflicht("SC_OAUTH_CLIENT_SECRET")
SC_OAUTH_CLIENT_ZERT_DATEI = wahlweise("SC_OAUTH_CLIENT_ZERT_DATEI")
SC_OAUTH_CLIENT_SCHLUESSEL_DATEI = wahlweise("SC_OAUTH_CLIENT_SCHLUESSEL_DATEI")
SC_OAUTH_CA_DATEI = wahlweise("SC_OAUTH_CA_DATEI")
SC_OAUTH_PROXY_URL = wahlweise("SC_OAUTH_PROXY_URL")
SC_DATENVERZEICHNIS = wahlweise("SC_DATENVERZEICHNIS", "/var/lib/schwabencode")
SC_ABGLEICH_TAKT_S = int(wahlweise("SC_ABGLEICH_TAKT_S", "60"))
SC_SCHEIN_KI = wahlweise("SC_SCHEIN_KI", "0") == "1"
SC_SMTP_URL = wahlweise("SC_SMTP_URL")
SC_TELEGRAM_TOKEN = wahlweise("SC_TELEGRAM_TOKEN")
SC_PROTOKOLLSTUFE = wahlweise("SC_PROTOKOLLSTUFE", "INFO")
if SC_PROTOKOLLSTUFE not in ("INFO", "DEBUG"):
    raise ImproperlyConfigured("SC_PROTOKOLLSTUFE muss INFO oder DEBUG sein")

DEBUG = False
ALLOWED_HOSTS = erlaubte_hosts(wahlweise("SC_ERLAUBTE_HOSTS"), SC_BASIS_URL)
CSRF_TRUSTED_ORIGINS = [herkunft(SC_BASIS_URL)]
# Läuft die Anwendung unter https, gehen Sitzungs- und CSRF-Cookie nur über TLS.
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SC_BASIS_URL.lower().startswith("https://")

# Datenbank-Cache für die Sichtbarkeitsprüfung (09 §2); die Tabelle legt `createcachetable` an.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "schwabencode_cache",
    }
}

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "procrastinate.contrib.django",
    "schwabencode_web.konten",
    "schwabencode_web.projekte",
    "schwabencode_web.aufgaben",
    "schwabencode_web.forgejo",
    "schwabencode_web.uebersicht",
    "schwabencode_web.laeufe",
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
    "schwabencode_web.ausnahmen.SpiegelNichtBereitMiddleware",
]

ROOT_URLCONF = "schwabencode_web.urls"
ASGI_APPLICATION = "schwabencode_web.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [PAKET / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "schwabencode_web.kontext.instanz",
            ],
        },
    },
]

DATABASES = {"default": datenbank_aus_url(wahlweise("SC_DB_URL", DB_URL_VORGABE))}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "konten.Nutzer"

LANGUAGE_CODE = "de"
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [PAKET / "static"]
STATIC_ROOT = Path(SC_DATENVERZEICHNIS) / "static"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "zeile": {
            "()": "schwabencode_web.protokoll.SchwaerzendeZeile",
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        }
    },
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "zeile",
        },
    },
    "root": {"handlers": ["stdout"], "level": SC_PROTOKOLLSTUFE},
}

# Seiten mit Anmeldepflicht leiten hierher (09 §1, A480). Die Seite selbst gehört zur Anmeldung.
LOGIN_URL = "/anmelden/"

# Kopf, in dem ein vertrauenswürdiger Proxy die Client-Adresse anhängt (etwa `X-Forwarded-For`).
# Vorgabe leer: Die Bremse der Anmeldung nimmt dann nur `REMOTE_ADDR` (A490, vgl. A418).
SC_PROXY_ADRESSKOPF = wahlweise("SC_PROXY_ADRESSKOPF")


def proxy_ssl_kopf(basis_url: str, adresskopf: str) -> tuple[str, str] | None:
    """`SECURE_PROXY_SSL_HEADER` (A418, A461): nur, wenn die Anwendung unter https läuft UND ein
    vertrauenswürdiger Proxy über `SC_PROXY_ADRESSKOPF` erklärt ist. Dann gilt sein
    `X-Forwarded-Proto: https` als TLS. Sonst ungesetzt."""
    if adresskopf and basis_url.lower().startswith("https://"):
        return ("HTTP_X_FORWARDED_PROTO", "https")
    return None


SECURE_PROXY_SSL_HEADER = proxy_ssl_kopf(SC_BASIS_URL, SC_PROXY_ADRESSKOPF)
