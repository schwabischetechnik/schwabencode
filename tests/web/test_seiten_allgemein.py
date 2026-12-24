"""Allgemeine Seiten (09 §4, Tabelle „Allgemein“; Tests nach 09 §9): in W3a „Mein Konto“.

Je Zeile und Rolle: Statuscode, erwartete und nicht erwartete Schaltflächen und Verweise.
"""

import pytest
from django.core.cache import cache
from django.utils import timezone

from schwabencode_web.sichtbarkeit import TokenUngueltig
from schwabencode_web.uebersicht.betrieb import herzschlag_schreiben
from tests.hilfen.spec_tabelle import Zeile, zeile_id, zeilen
from tests.hilfen.web_seiten import (
    Besetzung,
    ScheinAbfrage,
    angemeldet,
    besetzung,
    schein_einsetzen,
)

pytestmark = pytest.mark.db

TABELLE = zeilen("09-oberflaeche-und-rechte.md", "### Allgemein")
# Seiten, deren Test je Rolle in einer eigenen Datei steht (W5a); hier kein Fall und kein Skip.
ANDERSWO = {"Start": "tests/web/test_seiten_lesend_rechte.py::test_seite_je_rolle"}
WER = ("anonym", "inaktiv", "fremder", "leser", "admin", "instanz_admin")
FAELLE = [(z, w) for z in TABELLE for w in WER if z.name.split(" (")[0] not in ANDERSWO]
# Verweise des Seitenrahmens, die nur Instanz-Admins sehen.
INSTANZ_VERWEISE = (
    "/instanz/projekte/",
    "/instanz/nutzer/",
    "/instanz/modelle/",
    "/instanz/verbindungen/",
    "/instanz/betrieb/",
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


@pytest.mark.parametrize(("zeile", "wer"), FAELLE, ids=[zeile_id(z, w) for z, w in FAELLE])
def test_seite_je_rolle(b: Besetzung, zeile: Zeile, wer: str) -> None:
    seite = zeile.name.split(" (")[0]
    if seite == "Gesundheit":
        # 01 §9: ohne Anmeldung, für jeden gleich; 503 ohne Herzschlag, 200 mit.
        client = angemeldet(None if wer == "anonym" else b.nutzer(wer))
        assert client.get("/gesund").status_code == 503
        herzschlag_schreiben(timezone.now())
        assert client.get("/gesund").status_code == 200
        return
    if seite == "Anmeldung":
        # Ohne Anmeldung erreichbar, für jeden dieselbe Schaltfläche (09 §4).
        antwort = angemeldet(None if wer == "anonym" else b.nutzer(wer)).get("/anmelden/")
        assert antwort.status_code == 200
        assert "Mit Forgejo anmelden" in antwort.content.decode()
        return
    assert seite == "Mein Konto", f"Zeile ohne Erwartung: {seite}"
    antwort = angemeldet(None if wer == "anonym" else b.nutzer(wer)).get("/konto/")
    if wer in ("anonym", "inaktiv"):
        assert antwort.status_code == 302
        assert antwort["Location"] == "/anmelden/?next=/konto/"
        return
    text = antwort.content.decode()
    assert antwort.status_code == 200
    assert b.nutzer(wer).anzeigename in text
    for verweis in INSTANZ_VERWEISE:
        assert (verweis in text) is (wer == "instanz_admin")


def test_konto_zeigt_eigene_rollen(b: Besetzung) -> None:
    text = angemeldet(b.nutzer("leitung")).get("/konto/").content.decode()
    assert f"{b.projekt.name}: Leitung" in text


def test_konto_ohne_leserecht_keine_rolle(b: Besetzung, abfrage: ScheinAbfrage) -> None:
    abfrage.ergebnis = False
    text = angemeldet(b.nutzer("leitung")).get("/konto/").content.decode()
    assert b.projekt.name not in text


def test_ungueltiges_token_meldet_ab(b: Besetzung, abfrage: ScheinAbfrage) -> None:
    abfrage.fehler = TokenUngueltig("401")
    client = angemeldet(b.nutzer("leser"))
    antwort = client.get("/konto/")
    assert antwort.status_code == 302 and antwort["Location"].startswith("/anmelden/")
    assert "_auth_user_id" not in client.session


def test_konto_nur_get(b: Besetzung) -> None:
    assert angemeldet(b.nutzer("leser")).post("/konto/").status_code == 405
