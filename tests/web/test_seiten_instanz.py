"""Seiten der Verwaltung der Instanz (09 §4, Tabelle „Verwaltung der Instanz“; Tests nach 09 §9).

Je Zeile der Tabelle und je Rolle ein Fall: Statuscode, erwartete und nicht erwartete
Schaltflächen. Zeilen, die ein anderer Baustein baut, sind mit Grund übersprungen; eine neue Zeile
ohne Erwartung ist rot.
"""

import pytest
from django.core.cache import cache

from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.models import Modellprofil, Projekt
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.spec_tabelle import Zeile, zeile_id, zeilen
from tests.hilfen.web_seiten import (
    Besetzung,
    ScheinAbfrage,
    angemeldet,
    besetzung,
    schein_einsetzen,
)

pytestmark = pytest.mark.db

TABELLE = zeilen("09-oberflaeche-und-rechte.md", "### Verwaltung der Instanz (nur Instanz-Admin)")

# Seite -> (Adresse, Schaltflächen, die nur der Instanz-Admin sieht)
SEITEN = {
    "Projekte": ("/instanz/projekte/", ["Projekt anlegen"]),
    "Nutzer": ("/instanz/nutzer/", ["Deaktivieren", "Zum Instanz-Admin machen"]),
    "Modellprofile": ("/instanz/modelle/", ["Profil speichern"]),
    "Verbindungen": ("/instanz/verbindungen/", ["Verbindung anlegen"]),
    "Betrieb": ("/instanz/betrieb/", ["Abgleich je Projekt"]),  # B8
}
# Zurückgestellter Umfang (verfahren-neu, Ziel G-002, A1689): kein Fall statt eines Skips.
ZURUECKGESTELLT = {"Definitionsvorschläge": "G-002 Definitionsvorschläge"}
WER = ("anonym", "inaktiv", "fremder", "leser", "entwickler", "leitung", "admin", "instanz_admin")
FAELLE = [(z, w) for z in TABELLE for w in WER if z.name.split(" (")[0] not in ZURUECKGESTELLT]


def _seite(zeile: Zeile) -> str:
    return zeile.name.split(" (")[0]


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    cache.clear()
    schein_einsetzen(monkeypatch, ScheinAbfrage(ergebnis=True))
    return besetzung()


@pytest.mark.parametrize(("zeile", "wer"), FAELLE, ids=[zeile_id(z, w) for z, w in FAELLE])
def test_seite_je_rolle(b: Besetzung, zeile: Zeile, wer: str) -> None:
    seite = _seite(zeile)
    assert seite in SEITEN, f"Zeile ohne Erwartung: {seite}"
    adresse, schaltflaechen = SEITEN[seite]
    antwort = angemeldet(None if wer == "anonym" else b.nutzer(wer)).get(adresse)
    text = antwort.content.decode()
    if wer in ("anonym", "inaktiv"):
        assert antwort.status_code == 302
        assert antwort["Location"].startswith("/anmelden/?next=")
    elif wer == "instanz_admin":
        assert antwort.status_code == 200
        for s in schaltflaechen:
            assert s in text
    else:
        assert antwort.status_code == 403
        assert "Nötige Rolle: Instanz-Admin" in text
        for s in schaltflaechen:
            assert s not in text


# --- Projekte --------------------------------------------------------------------------------


def _neu(forgejo: int, sandbox: int, **werte: str) -> dict[str, object]:
    return {
        "neu-name": "Werkbank",
        "neu-kurz": "werkbank",
        "neu-forgejo": forgejo,
        "neu-repo_besitzer": "werkstatt",
        "neu-repo_name": "werkbank",
        "neu-hauptzweig": "main",
        "neu-arbeitsort": "sandbox",
        "neu-sandbox": sandbox,
        "neu-sandbox_laufzeit": "podman",
    } | werte


def test_projekt_anlegen(b: Besetzung) -> None:
    f, s = fabrik.verbindung("forgejo"), fabrik.verbindung("ssh")
    antwort = angemeldet(b.instanz_admin).post("/instanz/projekte/", _neu(f.pk, s.pk))
    assert antwort.status_code == 302
    assert antwort["Location"] == "/p/werkbank/einrichtung/"
    assert Projekt.objects.get(kurz="werkbank").forgejo == f


def test_projekt_anlegen_fehler_am_feld(b: Besetzung) -> None:
    f, s = fabrik.verbindung("forgejo"), fabrik.verbindung("ssh")
    antwort = angemeldet(b.instanz_admin).post(
        "/instanz/projekte/", _neu(f.pk, s.pk, **{"neu-kurz": "Werk Bank"})
    )
    assert antwort.status_code == 200
    assert "Kleinbuchstaben" in antwort.content.decode()
    assert not Projekt.objects.filter(name="Werkbank").exists()


def test_projekt_anlegen_nur_forgejo_verbindungen_waehlbar(b: Besetzung) -> None:
    f, s = fabrik.verbindung("forgejo"), fabrik.verbindung("ssh")
    antwort = angemeldet(b.instanz_admin).post("/instanz/projekte/", _neu(s.pk, s.pk))
    assert antwort.status_code == 200
    assert not Projekt.objects.filter(name="Werkbank").exists()
    assert f.name in antwort.content.decode()


@pytest.mark.parametrize("wer", ["leser", "admin"])
def test_projekt_anlegen_ohne_recht(b: Besetzung, wer: str) -> None:
    f, s = fabrik.verbindung("forgejo"), fabrik.verbindung("ssh")
    antwort = angemeldet(b.nutzer(wer)).post("/instanz/projekte/", _neu(f.pk, s.pk))
    assert antwort.status_code == 403
    assert not Projekt.objects.filter(name="Werkbank").exists()


# --- Nutzer ----------------------------------------------------------------------------------


def test_nutzer_deaktivieren_mit_htmx(b: Besetzung) -> None:
    ziel = b.fremder
    antwort = angemeldet(b.instanz_admin).post(
        f"/instanz/nutzer/{ziel.pk}/", {"schalter": "aktiv", "wert": "0"}, HTTP_HX_REQUEST="true"
    )
    assert antwort.status_code == 200
    text = antwort.content.decode()
    assert text.lstrip().startswith(f'<tr id="nutzer-{ziel.pk}">') and "Aktivieren" in text
    assert not Nutzer.objects.get(pk=ziel.pk).is_active


def test_nutzer_zum_instanz_admin_ohne_htmx(b: Besetzung) -> None:
    ziel = b.fremder
    antwort = angemeldet(b.instanz_admin).post(
        f"/instanz/nutzer/{ziel.pk}/", {"schalter": "instanz_admin", "wert": "1"}
    )
    assert antwort.status_code == 302
    assert Nutzer.objects.get(pk=ziel.pk).ist_instanz_admin


def test_letzter_instanz_admin_auf_der_seite(b: Besetzung) -> None:
    antwort = angemeldet(b.instanz_admin).post(
        f"/instanz/nutzer/{b.instanz_admin.pk}/",
        {"schalter": "instanz_admin", "wert": "0"},
        HTTP_HX_REQUEST="true",
    )
    assert "letzte aktive Instanz-Admin" in antwort.content.decode()
    assert Nutzer.objects.get(pk=b.instanz_admin.pk).ist_instanz_admin


def test_letzter_instanz_admin_ohne_htmx_fehler_einmal(b: Besetzung) -> None:
    """Ohne JavaScript steht der Fehler oben auf der Seite, nicht in jeder Nutzerzeile."""
    antwort = angemeldet(b.instanz_admin).post(
        f"/instanz/nutzer/{b.instanz_admin.pk}/", {"schalter": "aktiv", "wert": "0"}
    )
    assert antwort.status_code == 400
    assert antwort.content.decode().count("letzte aktive Instanz-Admin") == 1


def test_unbekannter_schalter(b: Besetzung) -> None:
    antwort = angemeldet(b.instanz_admin).post(
        f"/instanz/nutzer/{b.fremder.pk}/", {"schalter": "is_superuser", "wert": "1"}
    )
    assert antwort.status_code == 400
    assert not Nutzer.objects.get(pk=b.fremder.pk).is_superuser


def test_nutzer_setzen_ohne_recht(b: Besetzung) -> None:
    antwort = angemeldet(b.nutzer("admin")).post(
        f"/instanz/nutzer/{b.fremder.pk}/", {"schalter": "instanz_admin", "wert": "1"}
    )
    assert antwort.status_code == 403
    assert not Nutzer.objects.get(pk=b.fremder.pk).ist_instanz_admin


def test_verwaltung_schuetzt_den_letzten_instanz_admin(b: Besetzung) -> None:
    """Zweiter Schreibweg `/verwaltung/` (02 §6) mit derselben Sperre (A478)."""
    ziel = b.instanz_admin
    adresse = f"/verwaltung/konten/nutzer/{ziel.pk}/change/"
    antwort = angemeldet(ziel).post(adresse, {"is_active": "on"})
    assert antwort.status_code == 200
    assert "letzte aktive Instanz-Admin" in antwort.content.decode()
    assert Nutzer.objects.get(pk=ziel.pk).ist_instanz_admin


# --- Modellprofile ---------------------------------------------------------------------------


def _profil(name: str, modell: str) -> dict[str, object]:
    p = f"profil-{name}"
    return {
        f"{p}-verbindung": "",
        f"{p}-modell": modell,
        f"{p}-kontextfenster": 32000,
        f"{p}-eingabe_budget": 16000,
        f"{p}-ausgabe_budget": 4000,
        f"{p}-zeichen_je_token": "3.0",
    }


def test_vier_instanzprofile_sichtbar(b: Besetzung) -> None:
    text = angemeldet(b.instanz_admin).get("/instanz/modelle/").content.decode()
    for name in ("klein", "pruefer", "schreiber", "chat"):
        assert f'id="profil-{name}"' in text


def test_instanzprofil_aendern_mit_htmx(b: Besetzung) -> None:
    antwort = angemeldet(b.instanz_admin).post(
        "/instanz/modelle/klein/", _profil("klein", "mini"), HTTP_HX_REQUEST="true"
    )
    assert antwort.status_code == 200 and "Gespeichert." in antwort.content.decode()
    assert Modellprofil.objects.get(projekt=None, name="klein").modell == "mini"


def test_instanzprofil_unbekannt(b: Besetzung) -> None:
    antwort = angemeldet(b.instanz_admin).post("/instanz/modelle/gross/", _profil("gross", "x"))
    assert antwort.status_code == 404


def test_instanzprofil_ohne_recht(b: Besetzung) -> None:
    antwort = angemeldet(b.nutzer("admin")).post(
        "/instanz/modelle/klein/", _profil("klein", "mini")
    )
    assert antwort.status_code == 403
    assert Modellprofil.objects.get(projekt=None, name="klein").modell == ""


def test_zurueckgestellte_seiten_stehen_in_der_tabelle() -> None:
    """Die Ausnahmen gelten nur für Zeilen, die es gibt (sonst veraltet die Liste unbemerkt)."""
    namen = {z.name.split(" (")[0] for z in TABELLE}
    assert set(ZURUECKGESTELLT) <= namen, sorted(set(ZURUECKGESTELLT) - namen)
