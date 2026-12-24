"""Django-Gerüst: Einstellungen (01 §7), Einstiegspunkt (A4), Verwaltung (02 §6), Grundvorlage
(09 §5) und vollständige Migrationen."""

import io
import sys
from datetime import timedelta

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from schwabencode_web import einstellungen
from schwabencode_web.__main__ import WEB_VORBEREITUNG, befehl
from schwabencode_web.verwaltung import NurLesen, verwaltung
from tests.hilfen import web_fabrik as fabrik

pytestmark = pytest.mark.db

# --- Einstellungen ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "erwartet"),
    [
        (
            "postgres://schwabencode@db/schwabencode",
            {
                "USER": "schwabencode",
                "PASSWORD": "",
                "HOST": "db",
                "PORT": "",
                "NAME": "schwabencode",
            },
        ),
        (
            "postgresql://nutzer:pa%40ss@db:5433/name",
            {"USER": "nutzer", "PASSWORD": "pa@ss", "HOST": "db", "PORT": "5433", "NAME": "name"},
        ),
        (
            "postgres://n%C3%BCtzer:p%C3%A4ss%25@db/name",
            {"USER": "nützer", "PASSWORD": "päss%", "HOST": "db", "PORT": "", "NAME": "name"},
        ),
        (
            "postgres://db/name",
            {"USER": "", "PASSWORD": "", "HOST": "db", "PORT": "", "NAME": "name"},
        ),
    ],
)
def test_datenbank_aus_url(url: str, erwartet: dict[str, str]) -> None:
    ergebnis = einstellungen.datenbank_aus_url(url)
    assert ergebnis["ENGINE"] == "django.db.backends.postgresql"
    assert {k: ergebnis[k] for k in erwartet} == erwartet


@pytest.mark.parametrize(
    "url",
    ["mysql://db/name", "postgres://db", "postgres://db/", "postgres:///name", "db/name", ""],
)
def test_datenbank_aus_url_lehnt_ab(url: str) -> None:
    with pytest.raises(ImproperlyConfigured):
        einstellungen.datenbank_aus_url(url)


@pytest.mark.parametrize(
    ("liste", "basis", "erwartet"),
    [
        ("", "https://sc.example.org/", ["sc.example.org"]),
        ("", "http://localhost:8000", ["localhost"]),
        ("", "https://Nutzer@SC.example.org:8443/pfad", ["sc.example.org"]),
        ("", "http://[::1]:8000/", ["[::1]"]),
        (
            "a.example.org, b.example.org",
            "https://sc.example.org",
            ["a.example.org", "b.example.org"],
        ),
    ],
)
def test_erlaubte_hosts(liste: str, basis: str, erwartet: list[str]) -> None:
    assert einstellungen.erlaubte_hosts(liste, basis) == erwartet


@pytest.mark.parametrize("basis", ["", "sc.example.org", "://"])
def test_erlaubte_hosts_ohne_host(basis: str) -> None:
    with pytest.raises(ImproperlyConfigured):
        einstellungen.erlaubte_hosts("", basis)


@pytest.mark.parametrize(
    ("basis", "erwartet"),
    [
        ("https://SC.example.org/pfad/", "https://sc.example.org"),
        ("HTTP://localhost:8000", "http://localhost:8000"),
        ("https://[::1]:8443/x", "https://[::1]:8443"),
    ],
)
def test_herkunft_fuer_csrf(basis: str, erwartet: str) -> None:
    assert einstellungen.herkunft(basis) == erwartet


@pytest.mark.django_db
def test_post_mit_origin_der_basis_url_besteht_csrf() -> None:
    """Eine Anfrage, deren Origin die Herkunft aus SC_BASIS_URL ist, scheitert nicht an CSRF."""
    from django.middleware.csrf import CsrfViewMiddleware
    from django.test import RequestFactory

    anfrage = RequestFactory().post("/", HTTP_ORIGIN=einstellungen.herkunft(settings.SC_BASIS_URL))
    mw = CsrfViewMiddleware(lambda r: None)
    assert mw._origin_verified(anfrage)


def test_pflichtvariable_fehlt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SC_BASIS_URL", raising=False)
    with pytest.raises(ImproperlyConfigured, match="SC_BASIS_URL"):
        einstellungen.pflicht("SC_BASIS_URL")
    monkeypatch.setenv("SC_BASIS_URL", "   ")
    with pytest.raises(ImproperlyConfigured):
        einstellungen.pflicht("SC_BASIS_URL")


def test_grundeinstellungen() -> None:
    assert settings.AUTH_USER_MODEL == "konten.Nutzer"
    assert settings.TIME_ZONE == "Europe/Berlin"
    assert settings.USE_TZ is True
    assert settings.LANGUAGE_CODE == "de"
    assert "procrastinate.contrib.django" in settings.INSTALLED_APPS
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"
    # 09 §2: Datenbank-Cache. Die Tests laufen über http, dort sind die Cookies nicht „secure“.
    assert settings.CACHES["default"]["BACKEND"] == "django.core.cache.backends.db.DatabaseCache"
    assert settings.SESSION_COOKIE_SECURE is settings.CSRF_COOKIE_SECURE is False


@pytest.mark.django_db
def test_datenbank_cache_arbeitet() -> None:
    from django.core.cache import cache

    cache.set("sicht:1:1", True, 60)
    assert cache.get("sicht:1:1") is True


# --- Einstiegspunkt --------------------------------------------------------------------------


def test_befehl_web() -> None:
    zeile = befehl(["web"])
    assert zeile[:2] == ["gunicorn", "schwabencode_web.asgi:application"]
    assert "uvicorn.workers.UvicornWorker" in zeile


def test_befehl_worker_mit_allen_warteschlangen() -> None:
    zeile = befehl(["worker"])
    assert zeile[:5] == [sys.executable, "-m", "django", "procrastinate", "worker"]
    assert zeile[zeile.index("--queues") + 1] == "ki,deploy,forgejo,standard"


def test_befehl_django() -> None:
    assert befehl(["migrate", "--noinput"]) == [
        sys.executable,
        "-m",
        "django",
        "migrate",
        "--noinput",
    ]


def test_web_vorbereitung_nach_13() -> None:
    """13 §1 Schritt 4: migrate, createcachetable, collectstatic vor dem Start von `web`."""
    assert [s[0] for s in WEB_VORBEREITUNG] == ["migrate", "createcachetable", "collectstatic"]


def test_befehl_ohne_argument() -> None:
    with pytest.raises(SystemExit):
        befehl([])


def test_asgi_laedt() -> None:
    from schwabencode_web.asgi import application

    assert callable(application)


# --- Verwaltung (02 §6) ----------------------------------------------------------------------


def test_alle_modelle_in_der_verwaltung() -> None:
    from django.apps import apps

    eigene = [
        m
        for m in apps.get_models()
        if m._meta.app_label in {"konten", "projekte", "aufgaben", "forgejo", "uebersicht"}
    ]
    # 21 Tabellen aus 02, dazu `Anmeldeversuch` (Bremse der Anmeldung, A490) und
    # `Einrichtungslauf` (Fortschritt von „Projekt einrichten“, A455).
    assert len(eigene) == 23
    for modell in eigene:
        assert modell in verwaltung._registry, modell.__name__


def test_verwaltung_nur_lesbar_ausser_nutzer() -> None:
    from django.test import RequestFactory

    anfrage = RequestFactory().get("/")
    for modell, eintrag in verwaltung._registry.items():
        if modell.__name__ == "Nutzer":
            aenderbar = set(eintrag.get_fields(anfrage)) - set(eintrag.readonly_fields)
            assert aenderbar == {"is_active", "ist_instanz_admin"}
            assert not eintrag.has_add_permission(anfrage)
            assert not eintrag.has_delete_permission(anfrage)
        else:
            assert isinstance(eintrag, NurLesen), modell.__name__


@pytest.mark.django_db
def test_verwaltung_nur_fuer_instanz_admin() -> None:
    adresse = reverse("verwaltung:index")
    client = Client()
    assert client.get(adresse).status_code == 302  # nicht angemeldet: zur Anmeldung
    normal = fabrik.nutzer("bert", is_staff=True)
    client.force_login(normal)
    assert client.get(adresse).status_code == 302
    admin = fabrik.nutzer("anna", ist_instanz_admin=True)
    client.force_login(admin)
    antwort = client.get(adresse)
    assert antwort.status_code == 200
    seite = client.get(reverse("verwaltung:aufgaben_aufgabe_add"))
    assert seite.status_code == 403
    nutzerseite = client.get(reverse("verwaltung:konten_nutzer_change", args=[normal.pk]))
    assert nutzerseite.status_code == 200


@pytest.mark.django_db
def test_verwaltung_nicht_mit_abgelaufenem_token() -> None:
    """09 §1: abgelaufen heißt abgemeldet, auch in `/verwaltung/` (kein Umweg an den Seiten)."""
    client = Client()
    admin = fabrik.nutzer(
        "anna", ist_instanz_admin=True, oauth_token_ablauf=timezone.now() - timedelta(minutes=1)
    )
    client.force_login(admin)
    assert client.get(reverse("verwaltung:index")).status_code == 302
    seite = reverse("verwaltung:konten_nutzer_change", args=[admin.pk])
    assert client.post(seite, {"is_active": "on", "ist_instanz_admin": "on"}).status_code == 302
    admin.oauth_token_ablauf = timezone.now() + timedelta(hours=1)
    admin.save()
    assert client.get(reverse("verwaltung:index")).status_code == 200  # Positivkontrolle


# --- Grundvorlage (09 §5) --------------------------------------------------------------------


def test_grundvorlage() -> None:
    from django.template.loader import render_to_string
    from django.test import RequestFactory

    html = render_to_string("basis.html", request=RequestFactory().get("/"))
    assert '<html lang="de">' in html
    assert "<header" in html and "<main" in html and "<footer" in html
    assert settings.SC_ANZEIGENAME in html
    assert "htmx.min.js" in html
    assert "X-CSRFToken" in html
    assert "Version" in html


def test_htmx_liegt_als_feste_kopie_vor() -> None:
    from django.contrib.staticfiles import finders

    assert finders.find("htmx.min.js") is not None
    assert finders.find("schwabencode.css") is not None


# --- Migrationen -----------------------------------------------------------------------------


@pytest.mark.django_db
def test_keine_ausstehenden_migrationen() -> None:
    ausgabe = io.StringIO()
    call_command("makemigrations", "--check", "--dry-run", stdout=ausgabe)
