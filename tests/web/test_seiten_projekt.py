"""Seiten eines Projekts (09 §4, Tabelle „Projekt“; Tests nach 09 §9): in W3a die Einrichtung.

Je Zeile und Rolle: Statuscode (302 ohne Anmeldung, 404 unsichtbar, 403 ohne Recht mit der
nötigen Rolle, 200), erwartete und nicht erwartete Schaltflächen. Dazu das Absenden der
Abschnitte mit und ohne htmx und die Sonderfälle aus 09 §2 (Instanz-Admin ohne Leserecht, E27).
"""

from typing import Any

import pytest
from django.core.cache import cache

from schwabencode_web.projekte.models import Modellprofil, Projekt, Rolle, Umgebung
from schwabencode_web.sichtbarkeit import TokenUngueltig
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.spec_tabelle import Zeile, zeile_id, zeilen
from tests.hilfen.web_seiten import (
    Besetzung,
    ScheinAbfrage,
    ScheinInstanz,
    angemeldet,
    besetzung,
    schein_einsetzen,
)

pytestmark = pytest.mark.db

TABELLE = zeilen("09-oberflaeche-und-rechte.md", "### Projekt")
# Zurückgestellter Umfang (verfahren-neu, Ziel G-002, A1689): kein Fall statt eines Skips.
ZURUECKGESTELLT = {
    "Abgeschlossene": "G-002 Archiv",  # /p/<kurz>/archiv/ (00 Z.66)
    "Kennzahlen": "G-002 Kennzahlen",
    "Definitionsvorschläge": "G-002 Definitionsvorschläge",
}
SCHALTFLAECHEN = (
    "Stammdaten speichern",
    "Arbeitsort speichern",
    "Umgebung speichern",
    "Rolle vergeben",
    "Profil speichern",
    "Verbindung speichern",
    "Projekt einrichten",
)
# Seiten, deren Test je Rolle in einer eigenen Datei steht (W5a); hier kein Fall und kein Skip.
ANDERSWO = {"Übersicht": "tests/web/test_seiten_lesend_rechte.py::test_seite_je_rolle"}
WER = ("anonym", "inaktiv", "fremder", "leser", "entwickler", "leitung", "admin", "instanz_admin")
FAELLE = [
    (z, w)
    for z in TABELLE
    for w in WER
    if z.name.split(" (")[0] not in ANDERSWO and z.name.split(" (")[0] not in ZURUECKGESTELLT
]
INSTANZ_VERWEISE = (
    "/instanz/projekte/",
    "/instanz/nutzer/",
    "/instanz/modelle/",
    "/instanz/verbindungen/",
)


@pytest.fixture
def abfrage(db: None, monkeypatch: pytest.MonkeyPatch) -> ScheinAbfrage:
    cache.clear()
    schein = ScheinAbfrage(ergebnis=True)
    schein_einsetzen(monkeypatch, schein)
    return schein


@pytest.fixture
def b(abfrage: ScheinAbfrage) -> Besetzung:
    return besetzung()


def _adresse(b: Besetzung, rest: str = "") -> str:
    return f"/p/{b.projekt.kurz}/einrichtung/{rest}"


@pytest.mark.parametrize(("zeile", "wer"), FAELLE, ids=[zeile_id(z, w) for z, w in FAELLE])
def test_seite_je_rolle(b: Besetzung, zeile: Zeile, wer: str) -> None:
    seite = zeile.name.split(" (")[0]
    assert seite == "Einrichtung", f"Zeile ohne Erwartung: {seite}"
    antwort = angemeldet(None if wer == "anonym" else b.nutzer(wer)).get(_adresse(b))
    text = antwort.content.decode()
    erwartet = {"anonym": 302, "inaktiv": 302, "fremder": 404, "admin": 200, "instanz_admin": 200}
    assert antwort.status_code == erwartet.get(wer, 403)
    if antwort.status_code == 403:
        assert "Nötige Rolle: Admin" in text
    for s in SCHALTFLAECHEN:
        assert (s in text) is (antwort.status_code == 200)
    for verweis in INSTANZ_VERWEISE:
        assert (verweis in text) is (wer == "instanz_admin")


def test_unbekanntes_projekt_404(b: Besetzung) -> None:
    assert angemeldet(b.instanz_admin).get("/p/gibtsnicht/einrichtung/").status_code == 404


def test_ohne_leserecht(b: Besetzung, abfrage: ScheinAbfrage) -> None:
    """09 §2: Instanz-Admins erreichen die Verwaltung auch ohne Leserecht, Projekt-Admins nicht."""
    abfrage.ergebnis = False
    assert angemeldet(b.instanz_admin).get(_adresse(b)).status_code == 200
    assert angemeldet(b.nutzer("admin")).get(_adresse(b)).status_code == 404


def test_hinweis_bei_fremder_instanz(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    hinweis = "Sichtbarkeit wird nur über Rollen gesteuert"
    assert hinweis not in angemeldet(b.nutzer("admin")).get(_adresse(b)).content.decode()
    schein_einsetzen(
        monkeypatch, ScheinAbfrage(ergebnis=False), ScheinInstanz(fremd={b.projekt.forgejo_id})
    )
    antwort = angemeldet(b.nutzer("admin")).get(_adresse(b))
    assert antwort.status_code == 200 and hinweis in antwort.content.decode()


def test_ungueltiges_token_meldet_ab(b: Besetzung, abfrage: ScheinAbfrage) -> None:
    abfrage.fehler = TokenUngueltig("401")
    client = angemeldet(b.nutzer("admin"))
    antwort = client.get(_adresse(b))
    assert antwort.status_code == 302 and antwort["Location"].startswith("/anmelden/")
    assert "_auth_user_id" not in client.session


# --- Abschnitte absenden ---------------------------------------------------------------------


def _stammdaten(p: Projekt, **werte: Any) -> dict[str, Any]:
    daten: dict[str, Any] = {
        "stammdaten-name": p.name,
        "stammdaten-repo_besitzer": p.repo_besitzer,
        "stammdaten-repo_name": p.repo_name,
        "stammdaten-hauptzweig": p.hauptzweig,
        "stammdaten-chat_darf_lesen": "on",
        "stammdaten-aktiv": "on",
    }
    return daten | {f"stammdaten-{k}": v for k, v in werte.items()}


def test_stammdaten_ohne_htmx(b: Besetzung) -> None:
    antwort = angemeldet(b.nutzer("admin")).post(
        _adresse(b, "stammdaten/"), _stammdaten(b.projekt, name="Umbenannt")
    )
    assert antwort.status_code == 302
    assert antwort["Location"] == _adresse(b) + "#stammdaten"
    assert Projekt.objects.get(pk=b.projekt.pk).name == "Umbenannt"


def test_stammdaten_mit_htmx(b: Besetzung) -> None:
    antwort = angemeldet(b.nutzer("admin")).post(
        _adresse(b, "stammdaten/"), _stammdaten(b.projekt, name="Neu"), HTTP_HX_REQUEST="true"
    )
    text = antwort.content.decode()
    assert antwort.status_code == 200
    assert text.startswith('<section id="stammdaten"') and "Gespeichert." in text


def test_stammdaten_fehler_am_feld(b: Besetzung) -> None:
    antwort = angemeldet(b.nutzer("admin")).post(
        _adresse(b, "stammdaten/"), _stammdaten(b.projekt, name="")
    )
    assert antwort.status_code == 200
    assert "errorlist" in antwort.content.decode()
    assert Projekt.objects.get(pk=b.projekt.pk).name == b.projekt.name


@pytest.mark.parametrize("wer", ["leser", "entwickler", "leitung"])
def test_absenden_ohne_recht(b: Besetzung, wer: str) -> None:
    antwort = angemeldet(b.nutzer(wer)).post(
        _adresse(b, "stammdaten/"), _stammdaten(b.projekt, name="Gekapert")
    )
    assert antwort.status_code == 403
    assert Projekt.objects.get(pk=b.projekt.pk).name == b.projekt.name


def test_einrichtung_nur_get_und_abschnitte_nur_post(b: Besetzung) -> None:
    client = angemeldet(b.nutzer("admin"))
    assert client.post(_adresse(b)).status_code == 405
    assert client.get(_adresse(b, "stammdaten/")).status_code == 405


def test_arbeitsort_ohne_sandbox_fehler(b: Besetzung) -> None:
    antwort = angemeldet(b.nutzer("admin")).post(
        _adresse(b, "arbeitsort/"),
        {
            "arbeitsort-arbeitsort": "sandbox",
            "arbeitsort-sandbox": "",
            "arbeitsort-sandbox_laufzeit": "podman",
        },
    )
    assert antwort.status_code == 200 and "errorlist" in antwort.content.decode()
    assert Projekt.objects.get(pk=b.projekt.pk).sandbox_id == b.projekt.sandbox_id


def test_umgebung_anlegen(b: Besetzung) -> None:
    ssh = fabrik.verbindung("ssh")
    antwort = angemeldet(b.nutzer("admin")).post(
        _adresse(b, "umgebung/dev/"),
        {
            "umgebung-dev-ssh": ssh.pk,
            "umgebung-dev-arbeitsverzeichnis": "/srv/arbeit",
            "umgebung-dev-erlaubte_befehle": "test, lint, bau",
        },
    )
    assert antwort.status_code == 302
    u = Umgebung.objects.get(projekt=b.projekt, art="dev")
    assert u.erlaubte_befehle == ["test", "lint", "bau"]


def test_umgebung_regel_test_und_lint(b: Besetzung) -> None:
    ssh = fabrik.verbindung("ssh")
    antwort = angemeldet(b.nutzer("admin")).post(
        _adresse(b, "umgebung/dev/"),
        {
            "umgebung-dev-ssh": ssh.pk,
            "umgebung-dev-arbeitsverzeichnis": "/srv/arbeit",
            "umgebung-dev-erlaubte_befehle": "bau",
        },
        HTTP_HX_REQUEST="true",
    )
    assert antwort.status_code == 200 and "errorlist" in antwort.content.decode()
    assert not Umgebung.objects.filter(projekt=b.projekt).exists()


def test_umgebung_unbekannte_art(b: Besetzung) -> None:
    assert angemeldet(b.nutzer("admin")).post(_adresse(b, "umgebung/test/"), {}).status_code == 404


def test_rolle_vergeben_und_entziehen(b: Besetzung) -> None:
    client = angemeldet(b.nutzer("admin"))
    antwort = client.post(
        _adresse(b, "rollen/"), {"rollen-nutzer": b.fremder.pk, "rollen-rolle": "entwickler"}
    )
    assert antwort.status_code == 302
    assert Rolle.objects.get(projekt=b.projekt, nutzer=b.fremder).rolle == "entwickler"
    antwort = client.post(_adresse(b, f"rollen/{b.fremder.pk}/entziehen/"), HTTP_HX_REQUEST="true")
    assert antwort.status_code == 200 and antwort.content.decode().startswith(
        '<section id="rollen"'
    )
    assert not Rolle.objects.filter(projekt=b.projekt, nutzer=b.fremder).exists()


def test_projektprofil_setzen_und_entfernen(b: Besetzung) -> None:
    client = angemeldet(b.nutzer("admin"))
    daten = {
        "profil-chat-verbindung": "",
        "profil-chat-modell": "plauder",
        "profil-chat-kontextfenster": 8000,
        "profil-chat-eingabe_budget": 4000,
        "profil-chat-ausgabe_budget": 1000,
        "profil-chat-zeichen_je_token": "3.5",
    }
    assert client.post(_adresse(b, "modelle/chat/"), daten).status_code == 302
    assert Modellprofil.objects.get(projekt=b.projekt, name="chat").modell == "plauder"
    text = client.get(_adresse(b)).content.decode()
    assert "Vorgabe der Instanz verwenden" in text
    assert client.post(_adresse(b, "modelle/chat/entfernen/")).status_code == 302
    assert not Modellprofil.objects.filter(projekt=b.projekt).exists()
    assert client.post(_adresse(b, "modelle/riesig/"), daten).status_code == 404


def test_htmx_aktualisiert_den_kopf(b: Besetzung) -> None:
    """A476 leert `eingerichtet_am`; die htmx-Antwort ersetzt auch den Kopf (hx-swap-oob)."""
    Projekt.objects.filter(pk=b.projekt.pk).update(eingerichtet_am="2026-12-01T10:00:00Z")
    antwort = angemeldet(b.nutzer("admin")).post(
        _adresse(b, "stammdaten/"),
        _stammdaten(b.projekt, hauptzweig="entwicklung"),
        HTTP_HX_REQUEST="true",
    )
    text = antwort.content.decode()
    assert '<div id="einrichtung-kopf" hx-swap-oob="true">' in text
    assert "Nicht eingerichtet" in text
    seite = angemeldet(b.nutzer("admin")).get(_adresse(b)).content.decode()
    assert "hx-swap-oob" not in seite and seite.count('id="einrichtung-kopf"') == 1


def test_htmx_ohne_anmeldung_leitet_ganze_seite_um(b: Besetzung) -> None:
    antwort = angemeldet(None).post(_adresse(b, "rollen/"), {}, HTTP_HX_REQUEST="true")
    assert antwort.status_code == 200
    assert antwort["HX-Redirect"] == "/anmelden/?next=/"


def test_absenden_ohne_anmeldung_ohne_htmx(b: Besetzung) -> None:
    antwort = angemeldet(None).post(_adresse(b, "rollen/"), {})
    assert antwort.status_code == 302 and antwort["Location"] == "/anmelden/?next=/"


def test_zurueckgestellte_seiten_stehen_in_der_tabelle() -> None:
    """Die Ausnahmen gelten nur für Zeilen, die es gibt (sonst veraltet die Liste unbemerkt)."""
    namen = {z.name.split(" (")[0] for z in TABELLE}
    assert set(ZURUECKGESTELLT) <= namen, sorted(set(ZURUECKGESTELLT) - namen)
